"""Tests for the daily token budget and the chat kill switch."""

from datetime import date

import pytest

from app.services import usage_budget
from app.services.usage_budget import DailyTokenBudget, estimate_tokens


class _Clock:
    def __init__(self) -> None:
        self.day = date(2026, 1, 1)

    def __call__(self) -> date:
        return self.day


def test_usage_adds_up_until_the_limit_is_reached() -> None:
    budget = DailyTokenBudget(lambda: 100)

    budget.record(60)
    assert not budget.is_exhausted()
    budget.record(40)
    assert budget.is_exhausted()
    assert budget.used == 100


def test_a_zero_limit_means_unlimited() -> None:
    budget = DailyTokenBudget(lambda: 0)

    budget.record(10_000_000)

    assert not budget.is_exhausted()


def test_negative_usage_is_ignored() -> None:
    budget = DailyTokenBudget(lambda: 100)

    budget.record(-50)

    assert budget.used == 0


def test_the_count_starts_again_on_a_new_utc_day() -> None:
    clock = _Clock()
    budget = DailyTokenBudget(lambda: 100, today=clock)
    budget.record(100)
    assert budget.is_exhausted()

    clock.day = date(2026, 1, 2)

    assert not budget.is_exhausted()
    assert budget.used == 0


def test_reset_clears_the_count() -> None:
    budget = DailyTokenBudget(lambda: 100)
    budget.record(100)

    budget.reset()

    assert budget.used == 0


def test_estimate_tokens_uses_about_four_characters_per_token() -> None:
    assert estimate_tokens("x" * 400) == 100
    assert estimate_tokens("hi", "") == 1
    assert estimate_tokens() == 0


def test_utc_today_is_a_date() -> None:
    assert isinstance(usage_budget.utc_today(), date)


def test_unavailable_reason_reports_the_kill_switch_then_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(usage_budget.settings, "chat_enabled", True)
    monkeypatch.setattr(usage_budget.settings, "chat_daily_token_budget", 10)
    assert usage_budget.chat_unavailable_reason() is None
    assert usage_budget.is_chat_available()

    usage_budget.token_budget.record(10)
    assert usage_budget.chat_unavailable_reason() == "budget"

    monkeypatch.setattr(usage_budget.settings, "chat_enabled", False)
    assert usage_budget.chat_unavailable_reason() == "disabled"
    assert not usage_budget.is_chat_available()
