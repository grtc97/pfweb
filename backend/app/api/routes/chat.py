"""Chatbot endpoints (plain JSON and streamed) and the shared rate limiter."""

import json
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import settings
from app.core.errors import raise_bad_request
from app.core.logging_config import request_id_var
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.openai_service import (
    INTERRUPTED_MESSAGE,
    ChatPlan,
    ChatStreamEvent,
    generate_chat_reply,
    plan_chat,
    stream_chat_reply,
)

logger = logging.getLogger("webpf")
router = APIRouter()
# Shared per-IP rate limiter (also used by the contact and feedback routes).
limiter = Limiter(key_func=get_remote_address)

# Stop proxies (and browsers) from buffering or caching the event stream.
STREAM_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


@router.post("/chat", response_model=ChatResponse)
@limiter.limit(f"{settings.chat_rate_limit}/minute")
async def chat(request: Request, body: ChatRequest) -> ChatResponse:
    """Answer a visitor question about the portfolio in one JSON response."""
    try:
        reply = await generate_chat_reply(body.message, body.history)
    except ValueError as exc:
        raise_bad_request(exc)

    return ChatResponse(answer=reply.answer, source=reply.source)


def format_sse(payload: dict[str, object]) -> str:
    """One server-sent event carrying a JSON payload."""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def event_payload(event: ChatStreamEvent, request_id: str) -> dict[str, object]:
    """The JSON the browser receives for one stream event."""
    if event.kind == "delta":
        return {"type": "delta", "text": event.text}
    if event.kind == "done":
        return {"type": "done", "source": event.source, "request_id": request_id}
    return {"type": "error", "message": event.text}


async def sse_events(plan: ChatPlan, request_id: str) -> AsyncIterator[str]:
    """Turn the answer stream into SSE text; unexpected errors end it cleanly."""
    try:
        async for event in stream_chat_reply(plan):
            yield format_sse(event_payload(event, request_id))
    except Exception:
        logger.exception("Chat stream failed unexpectedly")
        yield format_sse({"type": "error", "message": INTERRUPTED_MESSAGE})


@router.post("/chat/stream")
@limiter.limit(f"{settings.chat_rate_limit}/minute")
async def chat_stream(request: Request, body: ChatRequest) -> StreamingResponse:
    """Answer a visitor question as a stream of server-sent events.

    Events: ``{"type": "delta", "text"}`` pieces of the answer, then
    ``{"type": "done", "source", "request_id"}``, or ``{"type": "error",
    "message"}`` if it breaks off. Bad input is rejected with a normal 400
    before the stream starts.
    """
    try:
        plan = plan_chat(body.message, body.history)
    except ValueError as exc:
        raise_bad_request(exc)

    return StreamingResponse(
        sse_events(plan, request_id_var.get()),
        media_type="text/event-stream",
        headers=STREAM_HEADERS,
    )
