"""FastAPI entry point: builds the app and wires up middleware, routes and error handlers."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.api.routes.chat import limiter
from app.api.routes.chat import router as chat_router
from app.api.routes.contact import router as contact_router
from app.api.routes.feedback import router as feedback_router
from app.api.routes.health import router as health_router
from app.core import tracing
from app.core.client_ip import warn_if_visitors_share_limits
from app.core.config import settings
from app.core.logging_config import (
    REQUEST_ID_HEADER,
    configure_logging,
    request_context_middleware,
    resolve_log_format,
)
from app.rag.retriever import get_retriever
from app.services.budget_store import GEMINI_KEY_PREFIX, BudgetStore, redis_budget_store_from_url
from app.services.openai_service import gemini_configured
from app.services.usage_budget import gemini_budget, token_budget

configure_logging(resolve_log_format(settings.log_format, settings.environment), settings.log_level)
logger = logging.getLogger("webpf")


def _register_error_handlers(app: FastAPI) -> None:
    """Return JSON (never a traceback) for rate limits and unexpected errors."""
    # slowapi's handler is typed for RateLimitExceeded, narrower than Starlette expects.
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})


def _register_middleware(app: FastAPI) -> None:
    """Attach rate limiting and CORS for the configured frontend origins."""
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER],
    )
    # Added last so it is outermost: every request, including rate-limited and
    # CORS-rejected ones, gets a request ID and one summary log line.
    app.middleware("http")(request_context_middleware)


def _register_routes(app: FastAPI) -> None:
    """Mount the health, chat, feedback and contact routers under /api."""
    app.include_router(health_router, prefix="/api", tags=["health"])
    app.include_router(chat_router, prefix="/api", tags=["chat"])
    app.include_router(feedback_router, prefix="/api", tags=["chat"])
    app.include_router(contact_router, prefix="/api", tags=["contact"])

    @app.get("/")
    def root() -> dict[str, str]:
        return {"message": "webpf backend is running"}


# Startup must not hang on an unreachable Redis.
REDIS_STARTUP_TIMEOUT_SECONDS = 3


async def connect_budget_store() -> BudgetStore | None:
    """With REDIS_URL set, persist both token budgets there and load today's totals."""
    if not settings.redis_url:
        return None
    store = redis_budget_store_from_url(settings.redis_url)
    token_budget.attach_store(store)
    gemini_budget.attach_store(store.with_prefix(GEMINI_KEY_PREFIX))
    try:
        await asyncio.wait_for(
            asyncio.gather(token_budget.load_from_store(), gemini_budget.load_from_store()),
            timeout=REDIS_STARTUP_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        logger.warning("Redis did not answer at startup; counting tokens in memory until it does")
    return store


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Connect the token budgets to Redis and (with RAG on) load the BM25 model in the background."""
    store = await connect_budget_store()
    if settings.rag_enabled:
        retriever = get_retriever()
        if retriever is not None:
            asyncio.get_running_loop().run_in_executor(None, retriever.warm_up)
        else:
            logger.warning("RAG_ENABLED is true but QDRANT_URL is not set; answering from the full knowledge text")
    yield
    tracing.flush()  # send traces still queued in the background exporter
    if store is not None:
        for budget in (token_budget, gemini_budget):
            await budget.flush()
            budget.attach_store(None)
        await store.close()  # both budgets share this connection


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
    app.state.limiter = limiter

    _register_error_handlers(app)
    _register_middleware(app)
    _register_routes(app)

    logger.info(
        "%s started (chat_mode=%s, contact_mode=%s, rag_enabled=%s, gemini_backup=%s, redis=%s, tracing=%s)",
        settings.app_name,
        settings.chat_mode,
        settings.contact_mode,
        settings.rag_enabled,
        "on" if gemini_configured() else "off",
        "on" if settings.redis_url else "off",
        "on" if tracing.is_configured() else "off",
    )
    warn_if_visitors_share_limits()
    return app


app = create_app()
