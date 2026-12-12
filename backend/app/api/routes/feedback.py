"""Thumbs up/down on chatbot answers: logged, and attached to the answer's Langfuse trace as a score."""

import logging

from fastapi import APIRouter, Request

from app.api.routes.chat import limiter
from app.core.config import settings
from app.core.tracing import record_feedback
from app.schemas.chat import FeedbackRequest, FeedbackResponse

feedback_logger = logging.getLogger("webpf.feedback")
router = APIRouter()

# Only short excerpts are logged: enough to see what was rated.
QUESTION_LOG_CHARS = 300
ANSWER_LOG_CHARS = 500


def excerpt(text: str, limit: int) -> str:
    """Single-line, trimmed copy of ``text`` cut to ``limit`` characters."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def log_feedback(body: FeedbackRequest) -> None:
    """Write one ``webpf.feedback`` line for a rating."""
    feedback_logger.info(
        "Chat answer rated %s",
        body.rating,
        extra={
            "rating": body.rating,
            "rated_request_id": body.request_id,
            "answer_source": body.source,
            "question": excerpt(body.question, QUESTION_LOG_CHARS),
            "answer": excerpt(body.answer, ANSWER_LOG_CHARS),
        },
    )


@router.post("/feedback", response_model=FeedbackResponse)
@limiter.limit(f"{settings.feedback_rate_limit}/minute")
async def feedback(request: Request, body: FeedbackRequest) -> FeedbackResponse:
    """Record a visitor's rating of one chatbot answer (log line + Langfuse score when tracing is on)."""
    log_feedback(body)
    record_feedback(body.request_id, body.rating, body.source)
    return FeedbackResponse()
