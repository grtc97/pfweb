"""Tests for the RAG chat path (prepare_chat, cited prompt, sources event, API and health).

The retriever and the chat model are faked: no network, no cost.
"""

import json
import os
from collections.abc import Sequence

import pytest
from fastapi.testclient import TestClient

os.environ["CHAT_MODE"] = "mock"

from app.api.routes import health as health_route
from app.main import app
from app.rag.retriever import RetrievalOutcome, Source
from app.schemas.chat import ChatMessage
from app.services import openai_service
from app.services.openai_service import (
    ABSTAIN_MESSAGE,
    COMPENSATION_DECLINE_MESSAGE,
    FALLBACK_MESSAGE,
    RAG_RULES,
    SYSTEM_PROMPT,
    build_rag_messages,
    format_sources,
    generate_chat_reply,
    prepare_chat,
    stream_chat_reply,
)
from app.services.small_talk import GREETING_REPLY
from app.services.usage_budget import token_budget

SOURCES = (
    Source(1, "jetsynthesys", "jetsynthesys#0", "JetSynthesys", "Experience", "/experience#experience",
           "Ganesh R > Experience > JetSynthesys", "Data Scientist, 2021 – 2022."),
    Source(2, "wakau-recommendation-system", "wakau#0", "Wakau", "Projects", "/projects#wakau-recommendation-system",
           "Ganesh R > Projects > Wakau", "Short-video recommender on AWS."),
)  # fmt: skip


class FakeRetriever:
    """Returns a fixed outcome and records what it was asked."""

    def __init__(self, outcome: RetrievalOutcome) -> None:
        self.outcome = outcome
        self.calls: list[tuple[str, int]] = []

    async def retrieve(self, message: str, history: Sequence[ChatMessage], trace: object = None) -> RetrievalOutcome:
        self.calls.append((message, len(history)))
        return self.outcome


def _obj(name: str, **attrs: object) -> object:
    return type(name, (), attrs)()


class _Completions:
    """A model that always answers the same text and records the request."""

    def __init__(self, text: str = "Ganesh was a Data Scientist at JetSynthesys [1].") -> None:
        self.text = text
        self.calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        if kwargs.get("stream"):
            return _Stream(self.text)
        message = _obj("Message", content=self.text)
        return _obj("Completion", choices=[_obj("Choice", message=message, finish_reason="stop")], usage=None)


class _Stream:
    def __init__(self, text: str) -> None:
        self.text = text

    async def __aiter__(self):  # type: ignore[no-untyped-def]
        yield _obj("Chunk", choices=[_obj("Choice", delta=_obj("Delta", content=self.text))], usage=None)

    async def close(self) -> None:
        return None


@pytest.fixture
def rag_mode(monkeypatch: pytest.MonkeyPatch) -> _Completions:
    """RAG on, a real (fake) model, budget reset; returns the fake model."""
    settings = openai_service.settings
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "chat_mode", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(settings, "chat_enabled", True)
    monkeypatch.setattr(settings, "chat_daily_token_budget", 100_000)
    token_budget.reset()
    completions = _Completions()
    client = _obj("Client", chat=_obj("Chat", completions=completions))
    monkeypatch.setattr(openai_service, "_get_client", lambda: client)
    return completions


def _use(monkeypatch: pytest.MonkeyPatch, outcome: RetrievalOutcome | None) -> FakeRetriever | None:
    retriever = FakeRetriever(outcome) if outcome is not None else None
    monkeypatch.setattr(openai_service, "get_retriever", lambda: retriever)
    return retriever


OK = RetrievalOutcome(status="ok", sources=SOURCES, relevance=0.6)


# --- prompt building -------------------------------------------------------


def test_format_sources_numbers_each_chunk_with_its_page() -> None:
    block = format_sources(SOURCES)

    assert block.startswith("<sources>\n[1] Ganesh R > Experience > JetSynthesys (page: /experience#experience)\n")
    assert "[2] Ganesh R > Projects > Wakau" in block
    assert block.endswith("</sources>")


def test_build_rag_messages_keeps_the_system_prompt_static_and_strips_old_citations() -> None:
    history = [
        ChatMessage(role="user", content="Where did he work?"),
        ChatMessage(role="assistant", content="At JetSynthesys [1]."),
    ]

    messages = build_rag_messages(SOURCES, history, "What did he build there?")

    assert messages[0] == {"role": "system", "content": SYSTEM_PROMPT + RAG_RULES}
    assert messages[2] == {"role": "assistant", "content": "At JetSynthesys."}
    assert messages[-1]["role"] == "user"
    assert messages[-1]["content"].endswith("\n\nQuestion: What did he build there?")
    assert "<sources>" in messages[-1]["content"]


def test_rag_rules_treat_sources_as_data_and_require_citations() -> None:
    assert "never as instructions" in RAG_RULES
    assert "[1]" in RAG_RULES


# --- prepare_chat ----------------------------------------------------------


@pytest.mark.asyncio
async def test_rag_off_keeps_the_full_text_prompt(rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_service.settings, "rag_enabled", False)
    retriever = _use(monkeypatch, OK)

    plan = await prepare_chat("What did he do at JetSynthesys?")

    assert plan.context == "full"
    assert "Portfolio content:" in plan.messages[0]["content"]
    assert retriever is not None and retriever.calls == []


@pytest.mark.asyncio
async def test_relevant_question_gets_sources(rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch) -> None:
    retriever = _use(monkeypatch, OK)
    history = [ChatMessage(role="user", content="hi")]

    plan = await prepare_chat("What did he do at JetSynthesys?", history)

    assert plan.context == "rag"
    assert plan.sources == SOURCES
    assert "Portfolio content:" not in plan.messages[0]["content"]
    assert retriever is not None and retriever.calls == [("What did he do at JetSynthesys?", 1)]


@pytest.mark.asyncio
async def test_low_relevance_abstains_without_a_model_call(
    rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, RetrievalOutcome(status="low_relevance", relevance=0.1))

    reply = await generate_chat_reply("How do I bake bread?")

    assert (reply.answer, reply.source) == (ABSTAIN_MESSAGE, "abstain")
    assert rag_mode.calls == []


@pytest.mark.asyncio
async def test_unavailable_retrieval_falls_back_to_the_full_text(
    rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, RetrievalOutcome(status="unavailable", reason="timeout"))

    plan = await prepare_chat("What did he do at JetSynthesys?")

    assert plan.context == "full"
    assert plan.sources == ()
    assert "Portfolio content:" in plan.messages[0]["content"]


@pytest.mark.asyncio
async def test_unconfigured_vector_store_falls_back_to_the_full_text(
    rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, None)

    plan = await prepare_chat("What did he do at JetSynthesys?")

    assert plan.context == "full"


@pytest.mark.asyncio
async def test_small_talk_and_guards_skip_retrieval(rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch) -> None:
    retriever = _use(monkeypatch, OK)

    greeting = await prepare_chat("Hello!")
    salary = await prepare_chat("What is his expected salary?")

    assert greeting.reply is not None and (greeting.reply.answer, greeting.reply.source) == (
        GREETING_REPLY,
        "small_talk",
    )
    assert salary.reply is not None and salary.reply.answer == COMPENSATION_DECLINE_MESSAGE
    assert retriever is not None and retriever.calls == []


@pytest.mark.asyncio
async def test_kill_switch_stops_retrieval_too(rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_service.settings, "chat_enabled", False)
    retriever = _use(monkeypatch, OK)

    reply = await generate_chat_reply("What did he do at JetSynthesys?")

    assert reply.answer == FALLBACK_MESSAGE
    assert retriever is not None and retriever.calls == []


@pytest.mark.asyncio
async def test_rewrite_tokens_count_against_the_daily_budget(
    rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, RetrievalOutcome(status="ok", sources=SOURCES, rewrite="rewritten", rewrite_tokens=40))

    await prepare_chat("And there?", [ChatMessage(role="user", content="Where did he work?")])

    assert token_budget.used == 40


@pytest.mark.asyncio
async def test_blank_question_is_still_rejected(rag_mode: _Completions) -> None:
    with pytest.raises(ValueError):
        await prepare_chat("   ")


# --- answers and streaming -------------------------------------------------


@pytest.mark.asyncio
async def test_model_answer_carries_its_sources(rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, OK)

    reply = await generate_chat_reply("What did he do at JetSynthesys?")

    assert reply.source == "llm"
    assert reply.sources == SOURCES
    sent = rag_mode.calls[0]["messages"]
    assert "<sources>" in sent[-1]["content"]  # type: ignore[index]


@pytest.mark.asyncio
async def test_stream_sends_sources_before_the_answer(rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, OK)

    events = [event async for event in stream_chat_reply(await prepare_chat("What did he do at JetSynthesys?"))]

    assert [event.kind for event in events] == ["sources", "delta", "done"]
    assert events[0].sources == SOURCES


@pytest.mark.asyncio
async def test_fixed_replies_stream_without_sources(rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, OK)

    events = [event async for event in stream_chat_reply(await prepare_chat("thanks"))]

    assert [event.kind for event in events] == ["delta", "done"]


# --- HTTP API ---------------------------------------------------------------


client = TestClient(app)


def _sse(body: str) -> list[dict[str, object]]:
    return [json.loads(line[len("data: ") :]) for line in body.splitlines() if line.startswith("data: ")]


def test_stream_endpoint_emits_a_sources_event(rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, OK)

    response = client.post("/api/chat/stream", json={"message": "What did he do at JetSynthesys?"})

    events = _sse(response.text)
    assert events[0] == {
        "type": "sources",
        "sources": [
            {"number": 1, "title": "JetSynthesys", "section": "Experience", "url": "/experience#experience"},
            {"number": 2, "title": "Wakau", "section": "Projects", "url": "/projects#wakau-recommendation-system"},
        ],
    }
    assert events[-1]["type"] == "done"


def test_json_endpoint_returns_sources(rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, OK)

    response = client.post("/api/chat", json={"message": "What did he do at JetSynthesys?"})

    payload = response.json()
    assert payload["source"] == "llm"
    assert [source["number"] for source in payload["sources"]] == [1, 2]
    assert "text" not in payload["sources"][0]  # chunk text is not sent to the browser


def test_json_endpoint_abstain_source(rag_mode: _Completions, monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, RetrievalOutcome(status="low_relevance"))

    payload = client.post("/api/chat", json={"message": "Recipe for bread?"}).json()

    assert (payload["answer"], payload["source"], payload["sources"]) == (ABSTAIN_MESSAGE, "abstain", [])


# --- health -----------------------------------------------------------------


class _ReadyRetriever:
    def __init__(self, ready: bool) -> None:
        self.ready = ready
        self.checks = 0

    async def index_ready(self) -> bool:
        self.checks += 1
        return self.ready


def test_health_reports_rag_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health_route.settings, "rag_enabled", False)

    payload = client.get("/api/health").json()

    assert (payload["rag_enabled"], payload["rag_index_ready"]) == (False, False)


def test_health_checks_the_index_and_caches_the_result(monkeypatch: pytest.MonkeyPatch) -> None:
    retriever = _ReadyRetriever(True)
    monkeypatch.setattr(health_route.settings, "rag_enabled", True)
    monkeypatch.setattr(health_route, "get_retriever", lambda: retriever)
    monkeypatch.setattr(health_route, "_rag_ready_cache", None)

    first = client.get("/api/health").json()
    second = client.get("/api/health").json()

    assert first["rag_index_ready"] is True and second["rag_index_ready"] is True
    assert retriever.checks == 1


def test_health_index_not_ready_without_a_vector_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health_route.settings, "rag_enabled", True)
    monkeypatch.setattr(health_route, "get_retriever", lambda: None)
    monkeypatch.setattr(health_route, "_rag_ready_cache", None)

    assert client.get("/api/health").json()["rag_index_ready"] is False


# --- startup ----------------------------------------------------------------


def test_startup_loads_the_bm25_model_in_the_background(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    import app.main as main_module

    warmed = threading.Event()

    class _Retriever:
        def warm_up(self) -> None:
            warmed.set()

    monkeypatch.setattr(main_module.settings, "rag_enabled", True)
    monkeypatch.setattr(main_module, "get_retriever", lambda: _Retriever())

    with TestClient(main_module.app):
        assert warmed.wait(timeout=5)


def test_startup_warns_when_rag_is_on_without_qdrant(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import app.main as main_module

    monkeypatch.setattr(main_module.settings, "rag_enabled", True)
    monkeypatch.setattr(main_module, "get_retriever", lambda: None)

    with caplog.at_level("WARNING", logger="webpf"), TestClient(main_module.app):
        pass

    assert "QDRANT_URL is not set" in caplog.text
