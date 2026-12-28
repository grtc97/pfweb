"""Tests for the Gemini backup model and its daily budget (offline).

The real openai SDK is used with a fake network (httpx.MockTransport), so the
requests we send and the error bodies we parse go through the real code.
"""

import json
from collections.abc import Callable, Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import AsyncOpenAI, RateLimitError

from app.api.routes.chat import limiter
from app.main import app
from app.rag.retriever import OpenAIQueryEncoder, Retriever, RetrieverConfig
from app.services import openai_service
from app.services.openai_service import (
    FALLBACK_MESSAGE,
    GEMINI_BASE_URL,
    INTERRUPTED_MESSAGE,
    generate_chat_reply,
    is_out_of_credit,
    model_options,
    plan_chat,
    stream_chat_reply,
)
from app.services.usage_budget import gemini_budget, token_budget
from tests.rag_fakes import FakeSparseEncoder

LUNA, MINI, GEMINI = "gpt-6-luna", "gpt-4o-mini", "gemini-3.8-flash"
QUESTION = "What does Ganesh do?"
OUT_OF_CREDIT = (429, {"error": {"message": "No credit.", "type": "insufficient_quota", "code": "insufficient_quota"}})
SERVER_ERROR = (500, {"error": {"message": "Oops.", "type": "server_error", "code": None}})

Failure = tuple[int, dict[str, object]]
Outcome = Failure | str


class FakeProviders:
    """Answers OpenAI and Gemini HTTP calls from a script: model -> error or answer text."""

    def __init__(self) -> None:
        self.outcomes: dict[str, Outcome] = {}
        self.usage: dict[str, int] | None = {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100}
        self.break_stream = False
        self.requests: list[tuple[httpx.URL, dict[str, object]]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append((request.url, body))
        outcome = self.outcomes[body["model"]]
        if not isinstance(outcome, str):
            return httpx.Response(outcome[0], json=outcome[1])
        if body.get("stream"):
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=self._sse(outcome))
        choice = {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": outcome}}
        return httpx.Response(200, json=self._payload([choice], self.usage))

    @staticmethod
    def _payload(choices: list[object], usage: object) -> dict[str, object]:
        return {"id": "x", "object": "chat.completion", "created": 1, "model": "m", "choices": choices, "usage": usage}

    def _sse(self, text: str) -> str:
        """Two text chunks, then either an error event or Gemini-style usage and the end marker."""
        half = len(text) // 2
        events: list[object] = [
            self._payload([{"index": 0, "delta": {"content": part}, "finish_reason": None}], None)
            for part in (text[:half], text[half:])
        ]
        events.append({"error": {"message": "broke"}} if self.break_stream else self._payload([], self.usage))
        return "".join(f"data: {json.dumps(event)}\n\n" for event in events) + "data: [DONE]\n\n"

    @property
    def models(self) -> list[str]:
        """The models asked for a chat answer, in order."""
        return [str(body["model"]) for url, body in self.requests if url.path.endswith("/chat/completions")]


@pytest.fixture
def providers(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeProviders]:
    """Chat in real mode with both providers configured, wired to a fake network."""
    fake = FakeProviders()
    settings = openai_service.settings
    for name, value in {
        "chat_mode": "openai",
        "chat_enabled": True,
        "openai_api_key": "sk-test",
        "openai_model": LUNA,
        "openai_fallback_model": MINI,
        "openai_temperature": 0.3,
        "gemini_api_key": "gemini-test",
        "gemini_fallback_model": GEMINI,
        "chat_daily_token_budget": 100_000,
        "gemini_daily_token_budget": 1_000,
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(openai_service, "_client", _client(fake))
    monkeypatch.setattr(openai_service, "_gemini_client", _client(fake, GEMINI_BASE_URL))
    limiter.reset()
    yield fake
    limiter.reset()


def _client(fake: Callable[[httpx.Request], httpx.Response], base_url: str | None = None) -> AsyncOpenAI:
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    return AsyncOpenAI(api_key="test", base_url=base_url, max_retries=0, http_client=http_client)


async def _ask(streaming: bool) -> tuple[str, str]:
    """The answer text and its source, through the streaming or the plain path."""
    if not streaming:
        reply = await generate_chat_reply(QUESTION)
        return reply.answer, reply.source
    events = [event async for event in stream_chat_reply(plan_chat(QUESTION))]
    return "".join(event.text for event in events if event.kind == "delta"), str(events[-1].source)


both_paths = pytest.mark.parametrize("streaming", [False, True], ids=["plain", "stream"])


# --- order of models -------------------------------------------------------------


def test_gemini_comes_last_and_is_off_without_a_key_or_model(
    providers: FakeProviders, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert [(option.model, option.provider) for option in model_options()] == [
        (LUNA, "openai"),
        (MINI, "openai"),
        (GEMINI, "gemini"),
    ]

    monkeypatch.setattr(openai_service.settings, "gemini_fallback_model", " ")
    assert [option.model for option in model_options()] == [LUNA, MINI]
    monkeypatch.setattr(openai_service.settings, "gemini_fallback_model", GEMINI)
    monkeypatch.setattr(openai_service.settings, "gemini_api_key", "")
    assert [option.model for option in model_options()] == [LUNA, MINI]


@both_paths
@pytest.mark.asyncio
async def test_out_of_credit_skips_the_second_openai_model(providers: FakeProviders, streaming: bool) -> None:
    providers.outcomes = {LUNA: OUT_OF_CREDIT, GEMINI: "Ganesh builds RAG systems."}

    assert await _ask(streaming) == ("Ganesh builds RAG systems.", "llm")
    assert providers.models == [LUNA, GEMINI]


@both_paths
@pytest.mark.asyncio
async def test_other_errors_keep_the_full_order(providers: FakeProviders, streaming: bool) -> None:
    providers.outcomes = {LUNA: SERVER_ERROR, MINI: SERVER_ERROR, GEMINI: "Backup answer."}

    assert await _ask(streaming) == ("Backup answer.", "llm")
    assert providers.models == [LUNA, MINI, GEMINI]


@both_paths
@pytest.mark.asyncio
async def test_when_gemini_fails_too_the_fixed_message_is_sent(providers: FakeProviders, streaming: bool) -> None:
    providers.outcomes = {LUNA: OUT_OF_CREDIT, GEMINI: SERVER_ERROR}

    assert await _ask(streaming) == (FALLBACK_MESSAGE, "fallback")


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"code": "insufficient_quota", "type": "insufficient_quota"}, True),
        ({"code": "credit_balance_exhausted", "type": "insufficient_quota"}, True),
        ({"code": "credit_balance_exhausted"}, True),
        ({"code": "project_spend_limit_exceeded"}, True),
        ({"code": "rate_limit_exceeded", "type": "requests"}, False),
        (None, False),
    ],
)
def test_out_of_credit_is_told_apart_from_a_normal_rate_limit(body: object, expected: bool) -> None:
    response = httpx.Response(429, request=httpx.Request("POST", "https://api.openai.com"))

    assert is_out_of_credit(RateLimitError("429", response=response, body=body)) is expected


# --- the Gemini request and a broken stream --------------------------------------


@both_paths
@pytest.mark.asyncio
async def test_gemini_gets_its_own_endpoint_and_options(providers: FakeProviders, streaming: bool) -> None:
    providers.outcomes = {LUNA: OUT_OF_CREDIT, GEMINI: "ok"}

    await _ask(streaming)

    url, body = providers.requests[-1]
    assert str(url) == f"{GEMINI_BASE_URL}chat/completions"
    assert body["max_completion_tokens"] == openai_service.settings.openai_max_completion_tokens
    assert body["reasoning_effort"] == "low"
    assert "temperature" not in body  # OPENAI_TEMPERATURE is for OpenAI only
    assert body.get("stream_options") == ({"include_usage": True} if streaming else None)
    assert providers.requests[0][1]["temperature"] == 0.3
    assert "reasoning_effort" not in providers.requests[0][1]


@pytest.mark.asyncio
async def test_a_gemini_stream_that_breaks_after_text_is_not_restarted(providers: FakeProviders) -> None:
    providers.outcomes = {LUNA: OUT_OF_CREDIT, GEMINI: "Ganesh builds"}
    providers.break_stream = True

    events = [event async for event in stream_chat_reply(plan_chat(QUESTION))]

    assert (events[-1].kind, events[-1].text) == ("error", INTERRUPTED_MESSAGE)
    assert providers.models == [LUNA, GEMINI]
    assert gemini_budget.used == token_budget.used > 0


def test_the_gemini_client_is_built_once_without_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_service, "_gemini_client", None)
    monkeypatch.setattr(openai_service.settings, "gemini_api_key", " gemini-test ")

    client = openai_service._get_gemini_client()

    assert (str(client.base_url), client.api_key, client.max_retries) == (GEMINI_BASE_URL, "gemini-test", 0)
    assert openai_service._get_gemini_client() is client


# --- budgets and the kill switch -------------------------------------------------


@both_paths
@pytest.mark.asyncio
async def test_gemini_tokens_count_towards_both_budgets(providers: FakeProviders, streaming: bool) -> None:
    providers.outcomes = {LUNA: OUT_OF_CREDIT, GEMINI: "ok"}

    await _ask(streaming)

    assert (token_budget.used, gemini_budget.used) == (100, 100)


@both_paths
@pytest.mark.asyncio
async def test_missing_gemini_usage_is_estimated(providers: FakeProviders, streaming: bool) -> None:
    providers.outcomes = {LUNA: OUT_OF_CREDIT, GEMINI: "ok"}
    providers.usage = None

    await _ask(streaming)

    assert gemini_budget.used == token_budget.used > 100  # about 4 characters per token of the full prompt


@pytest.mark.asyncio
async def test_openai_answers_do_not_use_the_gemini_budget(providers: FakeProviders) -> None:
    providers.outcomes = {LUNA: "ok"}

    await _ask(False)

    assert (token_budget.used, gemini_budget.used) == (100, 0)


@both_paths
@pytest.mark.asyncio
async def test_a_used_up_gemini_budget_skips_gemini(providers: FakeProviders, streaming: bool) -> None:
    providers.outcomes = {LUNA: OUT_OF_CREDIT, GEMINI: "never sent"}
    gemini_budget.record(1_000)

    assert await _ask(streaming) == (FALLBACK_MESSAGE, "fallback")
    assert providers.models == [LUNA]


@pytest.mark.asyncio
async def test_a_zero_gemini_budget_is_unlimited(providers: FakeProviders, monkeypatch: pytest.MonkeyPatch) -> None:
    providers.outcomes = {LUNA: OUT_OF_CREDIT, GEMINI: "ok"}
    monkeypatch.setattr(openai_service.settings, "gemini_daily_token_budget", 0)
    gemini_budget.record(1_000_000)

    assert await _ask(False) == ("ok", "llm")


@pytest.mark.parametrize("reason", ["kill switch", "shared budget"])
@pytest.mark.asyncio
async def test_the_kill_switch_and_shared_budget_stop_gemini_too(
    providers: FakeProviders, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    providers.outcomes = {LUNA: OUT_OF_CREDIT, GEMINI: "never sent"}
    if reason == "kill switch":
        monkeypatch.setattr(openai_service.settings, "chat_enabled", False)
    else:
        token_budget.record(100_000)

    assert await _ask(False) == (FALLBACK_MESSAGE, "fallback")
    assert providers.requests == []


# --- the whole path when OpenAI has no credit ------------------------------------


@pytest.mark.parametrize("history", [[], [{"role": "user", "content": "Tell me about Wakau"}]])
def test_rag_without_openai_credit_still_gets_a_gemini_answer(
    providers: FakeProviders, monkeypatch: pytest.MonkeyPatch, history: list[dict[str, str]]
) -> None:
    """API -> (rewrite fails) -> embedding fails -> full text -> gpt-6-luna fails -> Gemini streams."""
    embedding_model = "text-embedding-3-small"
    providers.outcomes = {embedding_model: OUT_OF_CREDIT, LUNA: OUT_OF_CREDIT, MINI: OUT_OF_CREDIT, GEMINI: "He does."}
    openai_client = openai_service._get_client()
    retriever = Retriever(
        qdrant=object(),  # type: ignore[arg-type]  # never reached: the embedding fails first
        chat_client=openai_client,
        dense=OpenAIQueryEncoder(openai_client, embedding_model, 512),
        sparse=FakeSparseEncoder(),
        config=RetrieverConfig.from_settings(),
    )
    monkeypatch.setattr(openai_service.settings, "rag_enabled", True)
    monkeypatch.setattr(openai_service, "get_retriever", lambda: retriever)

    response = TestClient(app).post("/api/chat/stream", json={"message": "What about it on AWS?", "history": history})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]

    assert "".join(event["text"] for event in events if event["type"] == "delta") == "He does."
    assert (events[-1]["type"], events[-1]["source"]) == ("done", "llm")
    assert not any(event["type"] == "sources" for event in events)
    rewrite = [MINI] if history else []  # only the failed follow-up rewrite uses gpt-4o-mini
    assert providers.models == [*rewrite, LUNA, GEMINI]
    assert any(url.path.endswith("/embeddings") for url, _ in providers.requests)
    system_prompt = providers.requests[-1][1]["messages"][0]["content"]  # type: ignore[index]
    assert "Portfolio content:" in system_prompt and "JetSynthesys" in system_prompt
