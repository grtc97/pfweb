"""Langfuse tracing for chat requests: one trace per question, with a span per step.

A trace looks like::

    chat (chain)                      question -> answer, source, context, prompt/index versions
    ├── rewrite-query (generation)    only for follow-ups: model, tokens
    ├── embed-query (embedding)       model, tokens
    ├── hybrid-search (retriever)     chunk ids, RRF scores, similarities, relevance, latency
    └── answer (generation)           model, prompt, answer, token usage (one per model tried)

Design rules:

- **Off unless configured:** without LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY
  every call is a no-op, so tests and local runs need nothing.
- **Never in the way:** the SDK exports spans from a background thread, and
  every call here is wrapped so a tracing problem is logged once and the
  answer goes on regardless.
- **Ratings join for free:** the trace id is derived from the request id
  (``trace_id_for``), so a 👍/👎 that arrives later with that request id is
  attached to the right trace as a score, with no lookup table.
- **Privacy:** e-mail addresses and phone numbers are masked before export.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Protocol

from app.core.config import settings

logger = logging.getLogger("webpf")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# A run of digits with optional spaces, dashes, dots or brackets and a leading "+".
_DIGIT_RUN = re.compile(r"(?<!\w)\+?\d[\d\s().-]{6,}\d(?!\w)")
# Phone numbers have 9-15 digits (E.164 max 15); fewer is more likely a date range such as "2021 - 2022".
_PHONE_DIGITS = range(9, 16)


def _mask_phone(match: re.Match[str]) -> str:
    """Replace a digit run only if it has a phone number's digit count."""
    digits = sum(char.isdigit() for char in match.group(0))
    return "[phone]" if digits in _PHONE_DIGITS else match.group(0)


class Observation(Protocol):
    """The part of a Langfuse span/generation this module uses."""

    def update(self, **fields: Any) -> Any: ...

    def end(self) -> Any: ...

    def start_observation(self, **fields: Any) -> Any: ...


class TracingClient(Protocol):
    """The part of the Langfuse client this module uses."""

    def start_observation(self, **fields: Any) -> Any: ...

    def create_score(self, **fields: Any) -> None: ...

    def flush(self) -> None: ...

    def shutdown(self) -> None: ...


def mask_pii(data: Any, **_kwargs: Any) -> Any:
    """Replace e-mail addresses and phone numbers in strings, recursively (Langfuse ``mask`` hook)."""
    if isinstance(data, str):
        return _DIGIT_RUN.sub(_mask_phone, _EMAIL.sub("[email]", data))
    if isinstance(data, list):
        return [mask_pii(item) for item in data]
    if isinstance(data, tuple):
        return tuple(mask_pii(item) for item in data)
    if isinstance(data, dict):
        return {key: mask_pii(value) for key, value in data.items()}
    return data


_warned = False


def _warn_once(action: str, exc: Exception) -> None:
    """Log the first tracing failure only (tracing must never flood the logs)."""
    global _warned
    if not _warned:
        _warned = True
        logger.warning("Langfuse tracing problem while trying to %s: %s (further errors not logged)", action, exc)


class _NoopObservation:
    """Stands in for a span when tracing is off or a call failed."""

    def update(self, **_fields: Any) -> _NoopObservation:
        return self

    def end(self) -> _NoopObservation:
        return self

    def start_observation(self, **_fields: Any) -> _NoopObservation:
        return self


NOOP = _NoopObservation()


class Span:
    """A safe handle on one observation: every method swallows (and logs once) tracing errors."""

    def __init__(self, observation: Any) -> None:
        self._observation = observation
        self.ended = False

    def update(self, **fields: Any) -> None:
        """Set output, metadata, usage, level ... on the observation."""
        try:
            self._observation.update(**fields)
        except Exception as exc:  # tracing must never break an answer
            _warn_once("update a span", exc)

    def end(self, **fields: Any) -> None:
        """Optionally update, then close the observation. Only the first call has any effect."""
        if self.ended:
            return
        self.ended = True
        if fields:
            self.update(**fields)
        try:
            self._observation.end()
        except Exception as exc:
            _warn_once("end a span", exc)

    def child(self, name: str, as_type: str = "span", **fields: Any) -> Span:
        """Start a nested observation (a no-op span if that fails)."""
        try:
            return Span(self._observation.start_observation(name=name, as_type=as_type, **fields))
        except Exception as exc:
            _warn_once(f"start span {name}", exc)
            return Span(NOOP)

    @contextmanager
    def step(self, name: str, as_type: str = "span", **fields: Any) -> Iterator[Span]:
        """A child span that ends when the block ends, marked ERROR if the block raises."""
        span = self.child(name, as_type, **fields)
        try:
            yield span
        except Exception as exc:
            span.end(level="ERROR", status_message=f"{type(exc).__name__}: {exc}")
            raise
        span.end()


class ChatTrace(Span):
    """The root span of one chat request, plus its trace id."""

    def __init__(self, observation: Any, trace_id: str | None) -> None:
        super().__init__(observation)
        self.trace_id = trace_id


DISABLED_TRACE = ChatTrace(NOOP, None)

_client: TracingClient | None = None
_client_checked = False


def is_configured() -> bool:
    """True when both Langfuse keys are set."""
    return bool(settings.langfuse_public_key and settings.langfuse_secret_key)


def build_client() -> TracingClient:
    """A Langfuse client from settings (spans export from a background thread)."""
    from langfuse import Langfuse

    kwargs: dict[str, Any] = {
        "public_key": settings.langfuse_public_key,
        "secret_key": settings.langfuse_secret_key,
        "environment": settings.environment,
        "release": os.environ.get("RENDER_GIT_COMMIT") or None,  # Render sets this on every deploy
        "sample_rate": settings.langfuse_sample_rate,
        "mask": mask_pii,
        "timeout": 5,
    }
    if settings.langfuse_host:
        kwargs["base_url"] = settings.langfuse_host
    return Langfuse(**kwargs)  # type: ignore[return-value]


def get_client() -> TracingClient | None:
    """The shared Langfuse client, or None when tracing is off (or the client can't be built)."""
    global _client, _client_checked
    if not _client_checked:
        _client_checked = True
        if is_configured():
            try:
                _client = build_client()
            except Exception as exc:
                _warn_once("create the Langfuse client", exc)
    return _client


def set_client(client: TracingClient | None) -> None:
    """Replace the shared client (tests, or after a settings change)."""
    global _client, _client_checked
    _client, _client_checked = client, True


def trace_id_for(request_id: str) -> str:
    """The Langfuse trace id for a request id: 32 hex characters, the same every time."""
    from langfuse import Langfuse

    return Langfuse.create_trace_id(seed=request_id)


def start_chat_trace(request_id: str, question: str, metadata: dict[str, Any] | None = None) -> ChatTrace:
    """Open the root span for one question (a disabled trace when tracing is off)."""
    client = get_client()
    if client is None or not request_id or request_id == "-":
        return DISABLED_TRACE
    try:
        trace_id = trace_id_for(request_id)
        root = client.start_observation(
            trace_context={"trace_id": trace_id},
            name="chat",
            as_type="chain",
            input={"question": question},
            metadata={"request_id": request_id, **(metadata or {})},
        )
    except Exception as exc:
        _warn_once("start a trace", exc)
        return DISABLED_TRACE
    return ChatTrace(root, trace_id)


def record_feedback(request_id: str, rating: str, source: str | None) -> bool:
    """Attach a visitor's 👍/👎 to the answer's trace as a ``user_feedback`` score (1 or 0)."""
    client = get_client()
    if client is None:
        return False
    try:
        client.create_score(
            name="user_feedback",
            value=1.0 if rating == "up" else 0.0,
            data_type="BOOLEAN",
            trace_id=trace_id_for(request_id),
            metadata={"answer_source": source},
        )
    except Exception as exc:
        _warn_once("record feedback", exc)
        return False
    return True


def flush() -> None:
    """Send everything still queued (call at shutdown)."""
    if _client is None:
        return
    try:
        _client.flush()
    except Exception as exc:
        _warn_once("flush traces", exc)
