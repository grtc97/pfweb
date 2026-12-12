"""Health-check endpoint used by the frontend status pill and Render."""

import time

from fastapi import APIRouter

from app.core.config import settings
from app.core.tracing import is_configured as tracing_configured
from app.rag.retriever import get_retriever
from app.services.chat_content_service import chat_content_exists, load_chat_content
from app.services.email_service import get_contact_mode, is_email_configured
from app.services.usage_budget import is_chat_available, token_budget

router = APIRouter()


def _is_openai_configured() -> bool:
    """True when chat can answer: an API key is set, or mock mode is on."""
    return bool(settings.openai_api_key) or settings.chat_mode.lower() == "mock"


# The index check is a Qdrant request; cache it so frequent health pings stay cheap.
RAG_READY_CACHE_SECONDS = 60
_rag_ready_cache: tuple[float, bool] | None = None


async def rag_index_ready() -> bool:
    """True when RAG is on and the live Qdrant index answers with at least one chunk (cached 60 s)."""
    global _rag_ready_cache
    if not settings.rag_enabled:
        return False
    now = time.monotonic()
    if _rag_ready_cache is not None and now - _rag_ready_cache[0] < RAG_READY_CACHE_SECONDS:
        return _rag_ready_cache[1]
    retriever = get_retriever()
    ready = retriever is not None and await retriever.index_ready()
    _rag_ready_cache = (now, ready)
    return ready


def _build_health_payload() -> dict[str, str | bool]:
    """Report chat and contact readiness without exposing any secrets.

    ``status`` reflects the chatbot only (it drives the chat status pill);
    contact-form readiness is reported separately.
    """
    chat_content_loaded = bool(load_chat_content())
    openai_configured = _is_openai_configured()
    # False when the kill switch is on or today's token budget is used up.
    chat_available = is_chat_available()

    return {
        "status": "ok" if chat_content_loaded and openai_configured and chat_available else "degraded",
        "chat_mode": settings.chat_mode,
        "chat_content_loaded": chat_content_loaded,
        "chat_content_file_exists": chat_content_exists(),
        "openai_configured": openai_configured,
        "chat_available": chat_available,
        "contact_mode": get_contact_mode(),
        "contact_configured": is_email_configured(),
    }


@router.get("/health")
async def health_check() -> dict[str, str | bool]:
    """Return the current health payload.

    ``rag_enabled`` / ``rag_index_ready`` describe retrieval and
    ``redis_configured`` / ``redis_ok`` the shared budget and rate-limit
    store. None of them affect ``status``: the chat falls back to the full
    knowledge text, and to in-memory counters, when they are unavailable.
    """
    payload = _build_health_payload()
    payload["rag_enabled"] = settings.rag_enabled
    payload["rag_index_ready"] = await rag_index_ready()
    # Redis keeps the token budget and rate limits across restarts. "ok" is
    # false until the first successful Redis call, or after a failed one.
    payload["redis_configured"] = bool(settings.redis_url)
    payload["redis_ok"] = token_budget.store_healthy is True
    payload["tracing_enabled"] = tracing_configured()
    return payload
