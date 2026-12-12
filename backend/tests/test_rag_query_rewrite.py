"""Tests for follow-up detection and query rewriting (app/rag/query_rewrite.py). No real API calls."""

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from openai import APIConnectionError

from app.rag.query_rewrite import (
    build_rewrite_messages,
    clean_rewrite,
    heuristic_query,
    last_user_question,
    looks_like_follow_up,
    rewrite_query,
    strip_citations,
)
from app.schemas.chat import ChatMessage

HISTORY = [
    ChatMessage(role="user", content="What did he do at JetSynthesys?"),
    ChatMessage(role="assistant", content="He built the Wakau recommender [1] on AWS [2]."),
]


class _Completions:
    def __init__(self, result: object = None, error: Exception | None = None, delay: float = 0) -> None:
        self.result, self.error, self.delay, self.kwargs = result, error, delay, None

    async def create(self, **kwargs: object) -> object:
        self.kwargs = kwargs
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.result


def _client(completions: _Completions) -> SimpleNamespace:
    return SimpleNamespace(chat=SimpleNamespace(completions=completions))


def _completion(text: str | None, tokens: int = 42) -> SimpleNamespace:
    message = SimpleNamespace(content=text)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=SimpleNamespace(total_tokens=tokens))


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("What about AWS?", True),
        ("And the second one?", True),
        ("Tell me more", True),
        ("Which tools did they use there?", True),
        ("Why?", True),
        ("Does he know Python and FastAPI well?", False),
        ("What projects has Ganesh built with LangChain?", False),
        ("Is he open to remote roles in Pune?", False),
        ("   ", False),
    ],
)
def test_looks_like_follow_up(message: str, expected: bool) -> None:
    assert looks_like_follow_up(message) is expected


def test_strip_citations() -> None:
    assert strip_citations("Built X [1] and Y [2][3].") == "Built X and Y."


def test_last_user_question_and_heuristic() -> None:
    assert last_user_question(HISTORY) == "What did he do at JetSynthesys?"
    assert heuristic_query("And AWS?", HISTORY) == "What did he do at JetSynthesys? And AWS?"
    assert heuristic_query("And AWS?", []) == "And AWS?"


def test_build_rewrite_messages_uses_recent_turns_without_citations() -> None:
    messages = build_rewrite_messages("And AWS?", HISTORY)

    assert messages[0]["role"] == "system"
    assert "assistant: He built the Wakau recommender on AWS." in messages[1]["content"]
    assert messages[1]["content"].endswith("Last question: And AWS?")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('"JetSynthesys AWS deployment"', "JetSynthesys AWS deployment"),
        ("", "fallback"),
        (None, "fallback"),
        ("x" * 301, "fallback"),
    ],
)
def test_clean_rewrite(text: str | None, expected: str) -> None:
    assert clean_rewrite(text, "fallback") == expected


@pytest.mark.asyncio
async def test_standalone_questions_are_not_rewritten() -> None:
    completions = _Completions()

    result = await rewrite_query(_client(completions), "m", "Does he know Python and FastAPI well?", HISTORY, 1)  # type: ignore[arg-type]

    assert (result.query, result.method, result.tokens) == ("Does he know Python and FastAPI well?", "original", 0)
    assert completions.kwargs is None


@pytest.mark.asyncio
async def test_no_history_means_no_rewrite() -> None:
    result = await rewrite_query(_client(_Completions()), "m", "And AWS?", [], 1)  # type: ignore[arg-type]

    assert result.method == "original"


@pytest.mark.asyncio
async def test_follow_up_is_rewritten_by_the_cheap_model() -> None:
    completions = _Completions(result=_completion("JetSynthesys AWS deployment"))

    result = await rewrite_query(_client(completions), "rewrite-model", "And AWS?", HISTORY, 1)  # type: ignore[arg-type]

    assert (result.query, result.method, result.tokens) == ("JetSynthesys AWS deployment", "rewritten", 42)
    assert completions.kwargs["model"] == "rewrite-model"  # type: ignore[index]
    assert completions.kwargs["temperature"] == 0  # type: ignore[index]


@pytest.mark.asyncio
async def test_rewrite_errors_fall_back_to_the_heuristic() -> None:
    error = APIConnectionError(request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"))

    result = await rewrite_query(_client(_Completions(error=error)), "m", "And AWS?", HISTORY, 1)  # type: ignore[arg-type]

    assert (result.query, result.method) == ("What did he do at JetSynthesys? And AWS?", "heuristic")


@pytest.mark.asyncio
async def test_rewrite_timeout_falls_back_to_the_heuristic() -> None:
    slow = _Completions(result=_completion("late"), delay=0.5)

    result = await rewrite_query(_client(slow), "m", "And AWS?", HISTORY, 0.01)  # type: ignore[arg-type]

    assert result.method == "heuristic"


@pytest.mark.asyncio
async def test_empty_rewrite_uses_the_heuristic_query() -> None:
    result = await rewrite_query(_client(_Completions(result=_completion(None))), "m", "And AWS?", HISTORY, 1)  # type: ignore[arg-type]

    assert result.query == "What did he do at JetSynthesys? And AWS?"
