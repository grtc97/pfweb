"""Tests for Langfuse tracing (app/core/tracing.py and its use in the chat path).

Offline: a recording fake client for the unit tests, and the real Langfuse
SDK writing to an in-memory span exporter for the end-to-end trace shape.
"""

import os
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

os.environ["CHAT_MODE"] = "mock"

from app.core import tracing
from app.core.logging_config import request_id_var
from app.core.tracing import (
    DISABLED_TRACE,
    NOOP,
    ChatTrace,
    Span,
    mask_pii,
    record_feedback,
    start_chat_trace,
    trace_id_for,
)
from app.main import app
from app.rag.retriever import RetrievalOutcome, Source
from app.services import openai_service
from app.services.openai_service import PROMPT_VERSION, generate_chat_reply, prepare_chat, stream_chat_reply
from app.services.usage_budget import token_budget

# --- a recording fake client ----------------------------------------------------


class FakeObservation:
    def __init__(self, log: list[tuple[str, str, dict[str, Any]]], name: str, fields: dict[str, Any]) -> None:
        self.log = log
        self.name = name
        self.fields = fields
        self.updates: list[dict[str, Any]] = []
        self.ended = 0
        log.append(("start", name, fields))

    def update(self, **fields: Any) -> "FakeObservation":
        self.updates.append(fields)
        return self

    def end(self) -> "FakeObservation":
        self.ended += 1
        self.log.append(("end", self.name, {}))
        return self

    def start_observation(self, **fields: Any) -> "FakeObservation":
        return FakeObservation(self.log, fields["name"], fields)


class FakeClient:
    def __init__(self) -> None:
        self.log: list[tuple[str, str, dict[str, Any]]] = []
        self.scores: list[dict[str, Any]] = []
        self.flushed = 0

    def start_observation(self, **fields: Any) -> FakeObservation:
        return FakeObservation(self.log, fields["name"], fields)

    def create_score(self, **fields: Any) -> None:
        self.scores.append(fields)

    def flush(self) -> None:
        self.flushed += 1

    def shutdown(self) -> None:
        return None


class Broken:
    """Every call raises: tracing must swallow it."""

    def __getattr__(self, name: str) -> Any:
        def fail(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError(f"{name} broke")

        return fail


@pytest.fixture
def fake_client() -> Iterator[FakeClient]:
    client = FakeClient()
    tracing.set_client(client)  # type: ignore[arg-type]
    token = request_id_var.set("req-abc123")
    yield client
    request_id_var.reset(token)
    tracing.set_client(None)


# --- unit tests --------------------------------------------------------------------


def test_trace_id_is_deterministic_per_request() -> None:
    first = trace_id_for("req-abc123")

    assert first == trace_id_for("req-abc123")
    assert first != trace_id_for("req-other")
    assert len(first) == 32 and int(first, 16) >= 0


def test_no_client_means_a_disabled_trace() -> None:
    tracing.set_client(None)

    assert start_chat_trace("req-1", "q") is DISABLED_TRACE
    assert record_feedback("req-1", "up", "llm") is False
    tracing.flush()  # nothing to flush, must not fail


def test_requests_without_an_id_are_not_traced(fake_client: FakeClient) -> None:
    assert start_chat_trace("-", "q") is DISABLED_TRACE
    assert fake_client.log == []


def test_root_span_uses_the_request_trace_id(fake_client: FakeClient) -> None:
    trace = start_chat_trace("req-abc123", "What did he build?", {"rag_enabled": True})

    _, name, fields = fake_client.log[0]
    assert name == "chat"
    assert fields["trace_context"] == {"trace_id": trace_id_for("req-abc123")}
    assert fields["as_type"] == "chain"
    assert fields["input"] == {"question": "What did he build?"}
    assert fields["metadata"] == {"request_id": "req-abc123", "rag_enabled": True}
    assert trace.trace_id == trace_id_for("req-abc123")


def test_spans_end_once_and_steps_mark_errors(fake_client: FakeClient) -> None:
    trace = start_chat_trace("req-abc123", "q")

    with trace.step("embed-query", "embedding") as span:
        span.update(usage_details={"input": 5})
    with pytest.raises(ValueError), trace.step("hybrid-search", "retriever"):
        raise ValueError("qdrant down")
    trace.end(output={"answer": "a"})
    trace.end(output={"answer": "again"})  # ignored

    names = [(event, name) for event, name, _ in fake_client.log]
    assert names == [
        ("start", "chat"),
        ("start", "embed-query"),
        ("end", "embed-query"),
        ("start", "hybrid-search"),
        ("end", "hybrid-search"),
        ("end", "chat"),
    ]


def test_tracing_errors_never_reach_the_caller(caplog: pytest.LogCaptureFixture) -> None:
    tracing._warned = False
    span = Span(Broken())

    span.update(output="x")
    child = span.child("c")
    child.end()
    span.end()

    assert isinstance(child, Span)
    assert caplog.text.count("Langfuse tracing problem") == 1
    tracing.set_client(Broken())  # type: ignore[arg-type]
    assert start_chat_trace("req-1", "q") is DISABLED_TRACE
    assert record_feedback("req-1", "up", None) is False
    tracing.flush()
    tracing.set_client(None)


def test_record_feedback_scores_the_answer_trace(fake_client: FakeClient) -> None:
    assert record_feedback("req-abc123", "down", "llm") is True

    assert fake_client.scores == [
        {
            "name": "user_feedback",
            "value": 0.0,
            "data_type": "BOOLEAN",
            "trace_id": trace_id_for("req-abc123"),
            "metadata": {"answer_source": "llm"},
        }
    ]


def test_mask_pii() -> None:
    data = {
        "question": "Mail me at jane.doe+jobs@example.co.in or call +91 98765 43210",
        "list": ["no pii", "ring 020-1234-5678"],
        "year": "Worked 2021 - 2022",
        "number": 7,
    }

    masked = mask_pii(data)

    assert masked["question"] == "Mail me at [email] or call [phone]"
    assert masked["list"] == ["no pii", "ring [phone]"]
    assert masked["year"] == "Worked 2021 - 2022"  # short number runs are left alone
    assert masked["number"] == 7
    assert mask_pii(("a@b.co",)) == ("[email]",)


def test_get_client_builds_only_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[bool] = []
    monkeypatch.setattr(tracing, "build_client", lambda: built.append(True) or FakeClient())
    monkeypatch.setattr(tracing, "_client_checked", False)
    monkeypatch.setattr(tracing.settings, "langfuse_public_key", "")
    assert tracing.get_client() is None

    monkeypatch.setattr(tracing, "_client_checked", False)
    monkeypatch.setattr(tracing.settings, "langfuse_public_key", "pk-lf-x")
    monkeypatch.setattr(tracing.settings, "langfuse_secret_key", "sk-lf-x")
    client = tracing.get_client()
    assert isinstance(client, FakeClient)
    assert tracing.get_client() is client and built == [True]
    tracing.set_client(None)


def test_build_client_passes_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class FakeLangfuse:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

    import langfuse

    monkeypatch.setattr(langfuse, "Langfuse", FakeLangfuse)
    monkeypatch.setattr(tracing.settings, "langfuse_public_key", "pk-lf-x")
    monkeypatch.setattr(tracing.settings, "langfuse_secret_key", "sk-lf-x")
    monkeypatch.setattr(tracing.settings, "langfuse_host", "https://us.cloud.langfuse.com")
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abc1234")

    tracing.build_client()

    assert captured["base_url"] == "https://us.cloud.langfuse.com"
    assert captured["release"] == "abc1234"
    assert captured["mask"] is mask_pii


def test_flush_calls_the_client(fake_client: FakeClient) -> None:
    tracing.flush()

    assert fake_client.flushed == 1


def test_feedback_endpoint_scores_the_trace(fake_client: FakeClient) -> None:
    response = TestClient(app).post("/api/feedback", json={"request_id": "req-abc123", "rating": "up", "source": "llm"})

    assert response.status_code == 200
    assert fake_client.scores[0]["value"] == 1.0
    assert fake_client.scores[0]["trace_id"] == trace_id_for("req-abc123")


def test_health_reports_tracing(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.routes import health

    monkeypatch.setattr(health, "tracing_configured", lambda: True)

    assert TestClient(app).get("/api/health").json()["tracing_enabled"] is True


# --- the chat path with a recording client ------------------------------------------

SOURCES = (
    Source(1, "jetsynthesys", "jetsynthesys#0", "JetSynthesys", "Experience", "/experience#experience", "H", "T"),
)


class FakeRetriever:
    def __init__(self, outcome: RetrievalOutcome) -> None:
        self.outcome = outcome
        self.traces: list[object] = []

    async def retrieve(self, message: str, history: object, trace: object = None) -> RetrievalOutcome:
        self.traces.append(trace)
        return self.outcome


def _obj(name: str, **attrs: object) -> object:
    return type(name, (), attrs)()


class FakeCompletions:
    async def create(self, **kwargs: object) -> object:
        usage = _obj("Usage", prompt_tokens=120, completion_tokens=30, total_tokens=150)
        if kwargs.get("stream"):
            return FakeStream(usage)
        message = _obj("Message", content="He was a Data Scientist [1].")
        return _obj("Completion", choices=[_obj("Choice", message=message, finish_reason="stop")], usage=usage)


class FakeStream:
    def __init__(self, usage: object) -> None:
        self.usage = usage

    async def __aiter__(self):  # type: ignore[no-untyped-def]
        yield _obj(
            "Chunk", choices=[_obj("Choice", delta=_obj("Delta", content="He was a Data Scientist [1]."))], usage=None
        )
        yield _obj("Chunk", choices=[], usage=self.usage)

    async def close(self) -> None:
        return None


@pytest.fixture
def rag_chat(monkeypatch: pytest.MonkeyPatch, fake_client: FakeClient) -> FakeRetriever:
    settings = openai_service.settings
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "chat_mode", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(settings, "chat_enabled", True)
    monkeypatch.setattr(settings, "chat_daily_token_budget", 100_000)
    token_budget.reset()
    client = _obj("Client", chat=_obj("Chat", completions=FakeCompletions()))
    monkeypatch.setattr(openai_service, "_get_client", lambda: client)
    retriever = FakeRetriever(RetrievalOutcome(status="ok", sources=SOURCES, index_version="portfolio_v3"))
    monkeypatch.setattr(openai_service, "get_retriever", lambda: retriever)
    return retriever


@pytest.mark.asyncio
async def test_rag_answer_is_traced_end_to_end(rag_chat: FakeRetriever, fake_client: FakeClient) -> None:
    reply = await generate_chat_reply("What did he do at JetSynthesys?")

    assert reply.source == "llm"
    assert isinstance(rag_chat.traces[0], ChatTrace)  # retrieval got the request's trace
    starts = {name: fields for event, name, fields in fake_client.log if event == "start"}
    assert starts["answer"]["as_type"] == "generation"
    assert starts["answer"]["metadata"] == {"context": "rag", "prompt_version": PROMPT_VERSION}
    ends = [name for event, name, _ in fake_client.log if event == "end"]
    assert ends == ["answer", "chat"]


@pytest.mark.asyncio
async def test_stream_trace_records_usage_and_time_to_first_token(
    rag_chat: FakeRetriever, fake_client: FakeClient
) -> None:
    plan = await prepare_chat("What did he do at JetSynthesys?")
    events = [event async for event in stream_chat_reply(plan)]

    assert [event.kind for event in events] == ["sources", "delta", "done"]
    assert plan.trace.ended
    assert plan.index_version == "portfolio_v3"


@pytest.mark.asyncio
async def test_fixed_replies_are_traced_and_closed(rag_chat: FakeRetriever, fake_client: FakeClient) -> None:
    plan = await prepare_chat("hello")

    assert plan.reply is not None and plan.trace.ended
    assert [name for event, name, _ in fake_client.log] == ["chat", "chat"]


@pytest.mark.asyncio
async def test_a_failed_plan_closes_the_trace_with_an_error(
    rag_chat: FakeRetriever, fake_client: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(openai_service.settings, "openai_api_key", "")

    with pytest.raises(ValueError):
        await prepare_chat("What did he do at JetSynthesys?")
    assert fake_client.log[-1][:2] == ("end", "chat")


def test_disabled_trace_is_harmless() -> None:
    DISABLED_TRACE.update(output="x")
    assert DISABLED_TRACE.child("x")._observation is NOOP


# --- the real Langfuse SDK, exporting to memory -------------------------------------


@pytest.mark.asyncio
async def test_real_sdk_produces_the_expected_trace_tree(rag_chat: FakeRetriever) -> None:
    from langfuse import Langfuse
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    client = Langfuse(public_key="pk-lf-test", secret_key="sk-lf-test", span_exporter=exporter, mask=mask_pii)
    tracing.set_client(client)  # type: ignore[arg-type]
    token = request_id_var.set("req-real-sdk")
    try:
        await generate_chat_reply("Email me at a@b.co: what did he do at JetSynthesys?")
        client.flush()
    finally:
        request_id_var.reset(token)
        tracing.set_client(None)
        client.shutdown()

    spans = {span.name: span for span in exporter.get_finished_spans()}
    assert {"chat", "answer"} <= set(spans)
    root, answer = spans["chat"], spans["answer"]
    assert format(root.context.trace_id, "032x") == trace_id_for("req-real-sdk")
    assert answer.parent is not None and answer.parent.span_id == root.context.span_id
    attributes = {key: str(value) for key, value in answer.attributes.items()}
    assert any("150" in value for key, value in attributes.items() if "usage" in key)
    root_input = " ".join(str(value) for key, value in root.attributes.items() if "input" in key)
    assert "[email]" in root_input and "a@b.co" not in root_input
