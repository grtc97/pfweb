"""Tests for the answer chain: fixed answers, model fallback, budget and streaming."""

import os

import httpx
import pytest
from openai import APIConnectionError

os.environ["CHAT_MODE"] = "mock"

import app.core.config as config_module
from app.core.config import get_settings

get_settings.cache_clear()
config_module.settings = get_settings()

from app.services import openai_service, usage_budget
from app.services.openai_service import (
    EMPTY_ANSWER_MESSAGE,
    FALLBACK_MESSAGE,
    INTERRUPTED_MESSAGE,
    ChatStreamEvent,
    generate_chat_reply,
    plan_chat,
    stream_chat_reply,
)
from app.services.usage_budget import token_budget

PRIMARY = "primary-model"
FALLBACK = "fallback-model"
JOB_QUESTION = "Are you looking for a new full-time role?"


def _connection_error() -> APIConnectionError:
    return APIConnectionError(request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"))


def _obj(name: str, **attrs: object) -> object:
    return type(name, (), attrs)()


def _completion(text: str | None, total_tokens: int | None = None) -> object:
    message = _obj("Message", content=text)
    choice = _obj("Choice", message=message, finish_reason="stop")
    usage = _obj("Usage", total_tokens=total_tokens) if total_tokens is not None else None
    return _obj("Completion", choices=[choice], usage=usage)


def _chunk(text: str | None = None, total_tokens: int | None = None) -> object:
    choices = [] if text is None else [_obj("Choice", delta=_obj("Delta", content=text))]
    usage = _obj("Usage", total_tokens=total_tokens) if total_tokens is not None else None
    return _obj("Chunk", choices=choices, usage=usage)


class _FakeStream:
    """Async-iterable stand-in for openai.AsyncStream; can fail part-way."""

    def __init__(self, chunks: list[object], fail_after: int | None = None) -> None:
        self.chunks = chunks
        self.fail_after = fail_after
        self.closed = False

    async def __aiter__(self):  # type: ignore[no-untyped-def]
        for index, chunk in enumerate(self.chunks):
            if self.fail_after is not None and index == self.fail_after:
                raise _connection_error()
            yield chunk

    async def close(self) -> None:
        self.closed = True


class _ScriptedCompletions:
    """Returns (or raises) a scripted result per model name and records calls."""

    def __init__(self, results: dict[str, object]) -> None:
        self.results = results
        self.calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        result = self.results[str(kwargs["model"])]
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
def openai_mode(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Real (non-mock) chat settings with two models and the budget enabled."""
    settings = openai_service.settings
    monkeypatch.setattr(settings, "chat_mode", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(settings, "openai_model", PRIMARY)
    monkeypatch.setattr(settings, "openai_fallback_model", FALLBACK)
    monkeypatch.setattr(settings, "chat_enabled", True)
    monkeypatch.setattr(settings, "chat_daily_token_budget", 1000)
    return monkeypatch


def _install(monkeypatch: pytest.MonkeyPatch, results: dict[str, object]) -> _ScriptedCompletions:
    completions = _ScriptedCompletions(results)
    client = _obj("Client", chat=_obj("Chat", completions=completions))
    monkeypatch.setattr(openai_service, "_get_client", lambda: client)
    return completions


async def _collect(question: str) -> list[ChatStreamEvent]:
    return [event async for event in stream_chat_reply(plan_chat(question))]


def _text(events: list[ChatStreamEvent]) -> str:
    return "".join(event.text for event in events if event.kind == "delta")


# --------------------------------------------------------------------------- #
# Client settings and model order
# --------------------------------------------------------------------------- #


def test_client_uses_the_configured_timeout_and_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openai_service, "_client", None)
    monkeypatch.setattr(openai_service.settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(openai_service.settings, "openai_timeout_seconds", 12)
    monkeypatch.setattr(openai_service.settings, "openai_max_retries", 1)

    client = openai_service._get_client()

    assert client.max_retries == 1
    assert client.timeout == 12
    assert openai_service._get_client() is client


@pytest.mark.parametrize(
    ("fallback", "expected"),
    [(FALLBACK, [PRIMARY, FALLBACK]), ("", [PRIMARY]), ("  ", [PRIMARY]), (PRIMARY, [PRIMARY])],
)
def test_candidate_models_skip_an_empty_or_duplicate_fallback(
    monkeypatch: pytest.MonkeyPatch, fallback: str, expected: list[str]
) -> None:
    monkeypatch.setattr(openai_service.settings, "openai_model", PRIMARY)
    monkeypatch.setattr(openai_service.settings, "openai_fallback_model", fallback)

    assert openai_service.candidate_models() == expected


# --------------------------------------------------------------------------- #
# Answers that never call the model
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_suggested_questions_get_the_fixed_answer_without_a_model_call(openai_mode: pytest.MonkeyPatch) -> None:
    completions = _install(openai_mode, {})

    reply = await generate_chat_reply("  are you looking for a new FULL-TIME role  ")

    assert reply.source == "suggested"
    assert "Pune" in reply.answer
    assert completions.calls == []
    assert token_budget.used == 0


@pytest.mark.asyncio
async def test_suggested_answers_work_even_when_chat_is_switched_off(openai_mode: pytest.MonkeyPatch) -> None:
    openai_mode.setattr(openai_service.settings, "chat_enabled", False)

    reply = await generate_chat_reply(JOB_QUESTION)

    assert reply.source == "suggested"


@pytest.mark.asyncio
async def test_kill_switch_returns_the_fallback_without_a_model_call(openai_mode: pytest.MonkeyPatch) -> None:
    openai_mode.setattr(openai_service.settings, "chat_enabled", False)
    completions = _install(openai_mode, {PRIMARY: _completion("never sent")})

    reply = await generate_chat_reply("What does Ganesh do?")

    assert reply.answer == FALLBACK_MESSAGE
    assert reply.source == "fallback"
    assert completions.calls == []


@pytest.mark.asyncio
async def test_a_used_up_daily_budget_returns_the_fallback(openai_mode: pytest.MonkeyPatch) -> None:
    completions = _install(openai_mode, {PRIMARY: _completion("ok")})
    token_budget.record(1000)

    reply = await generate_chat_reply("What does Ganesh do?")

    assert reply.source == "fallback"
    assert completions.calls == []


# --------------------------------------------------------------------------- #
# Non-streaming model chain
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_the_primary_model_answers_and_its_reported_tokens_are_counted(openai_mode: pytest.MonkeyPatch) -> None:
    _install(openai_mode, {PRIMARY: _completion("Ganesh builds RAG systems.", total_tokens=321)})

    reply = await generate_chat_reply("What does Ganesh do?")

    assert (reply.answer, reply.source, reply.model) == ("Ganesh builds RAG systems.", "llm", PRIMARY)
    assert token_budget.used == 321


@pytest.mark.asyncio
async def test_a_failing_primary_model_falls_back_to_the_second_model(openai_mode: pytest.MonkeyPatch) -> None:
    completions = _install(openai_mode, {PRIMARY: _connection_error(), FALLBACK: _completion("Fallback answer.")})

    reply = await generate_chat_reply("What does Ganesh do?")

    assert (reply.answer, reply.model) == ("Fallback answer.", FALLBACK)
    assert [call["model"] for call in completions.calls] == [PRIMARY, FALLBACK]


@pytest.mark.asyncio
async def test_tokens_are_estimated_when_the_provider_reports_no_usage(openai_mode: pytest.MonkeyPatch) -> None:
    _install(openai_mode, {PRIMARY: _completion("x" * 400)})

    await generate_chat_reply("What does Ganesh do?")

    # The prompt (system + portfolio content) plus a ~100-token answer.
    assert token_budget.used > 100


# --------------------------------------------------------------------------- #
# Streaming
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_a_fixed_answer_streams_as_one_piece(openai_mode: pytest.MonkeyPatch) -> None:
    events = await _collect(JOB_QUESTION)

    assert [event.kind for event in events] == ["delta", "done"]
    assert events[-1].source == "suggested"


@pytest.mark.asyncio
async def test_a_model_answer_streams_piece_by_piece_and_counts_tokens(openai_mode: pytest.MonkeyPatch) -> None:
    stream = _FakeStream([_chunk("Ganesh "), _chunk("builds "), _chunk(""), _chunk("agents."), _chunk(None, 250)])
    completions = _install(openai_mode, {PRIMARY: stream})

    events = await _collect("What does Ganesh do?")

    assert [event.text for event in events if event.kind == "delta"] == ["Ganesh ", "builds ", "agents."]
    assert (events[-1].kind, events[-1].source, events[-1].model) == ("done", "llm", PRIMARY)
    assert completions.calls[0]["stream"] is True
    assert completions.calls[0]["stream_options"] == {"include_usage": True}
    assert token_budget.used == 250
    assert stream.closed


@pytest.mark.asyncio
async def test_a_stream_that_fails_before_any_text_moves_to_the_fallback_model(
    openai_mode: pytest.MonkeyPatch,
) -> None:
    _install(
        openai_mode, {PRIMARY: _FakeStream([_chunk("lost")], fail_after=0), FALLBACK: _FakeStream([_chunk("Hi.")])}
    )

    events = await _collect("What does Ganesh do?")

    assert _text(events) == "Hi."
    assert events[-1].model == FALLBACK


@pytest.mark.asyncio
async def test_a_stream_that_breaks_mid_answer_ends_with_an_error_event(openai_mode: pytest.MonkeyPatch) -> None:
    completions = _install(openai_mode, {PRIMARY: _FakeStream([_chunk("Ganesh "), _chunk("more")], fail_after=1)})

    events = await _collect("What does Ganesh do?")

    assert _text(events) == "Ganesh "
    assert (events[-1].kind, events[-1].text) == ("error", INTERRUPTED_MESSAGE)
    assert len(completions.calls) == 1  # no second model: part of the answer was already shown
    assert token_budget.used > 0


@pytest.mark.asyncio
async def test_a_stream_with_no_text_sends_the_empty_answer_message(openai_mode: pytest.MonkeyPatch) -> None:
    _install(openai_mode, {PRIMARY: _FakeStream([_chunk(None, 50)])})

    events = await _collect("What does Ganesh do?")

    assert _text(events) == EMPTY_ANSWER_MESSAGE
    assert events[-1].source == "llm"


@pytest.mark.asyncio
async def test_when_every_model_fails_the_stream_sends_the_fallback(openai_mode: pytest.MonkeyPatch) -> None:
    _install(openai_mode, {PRIMARY: _connection_error(), FALLBACK: _connection_error()})

    events = await _collect("What does Ganesh do?")

    assert _text(events) == FALLBACK_MESSAGE
    assert events[-1].source == "fallback"


def test_plan_chat_rejects_blank_questions_before_any_stream_starts() -> None:
    with pytest.raises(ValueError, match="cannot be empty"):
        plan_chat("   ")


def test_budget_module_and_service_share_the_same_settings() -> None:
    # Guards the test setup above: monkeypatching one must affect the other.
    assert usage_budget.settings is openai_service.settings
