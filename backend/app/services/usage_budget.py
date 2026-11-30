"""Daily model-token budget and the chat kill switch.

The budget counts prompt + completion tokens per UTC day in memory. It is a
cost guard for a single small server: it resets when the process restarts and
is not shared between instances.
"""

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime

from app.core.config import settings

logger = logging.getLogger("webpf")

# Rough tokens-per-character ratio for English text, used when the provider
# does not report usage (e.g. a stream cut short).
CHARS_PER_TOKEN = 4


def utc_today() -> date:
    """Today's date in UTC (the budget's day boundary)."""
    return datetime.now(UTC).date()


def estimate_tokens(*texts: str) -> int:
    """Approximate the token count of some text (at least 1 per non-empty text)."""
    return sum(max(1, len(text) // CHARS_PER_TOKEN) for text in texts if text)


class DailyTokenBudget:
    """Counts tokens used today and says when a daily limit is reached.

    ``limit_getter`` is read on every check so a changed setting (or a test
    override) applies immediately; a limit of 0 means unlimited.
    """

    def __init__(self, limit_getter: Callable[[], int], today: Callable[[], date] = utc_today) -> None:
        self._limit_getter = limit_getter
        self._today = today
        self._day = today()
        self._used = 0

    def _roll_over(self) -> None:
        """Start a fresh count when the UTC day changes."""
        current = self._today()
        if current != self._day:
            logger.info("Daily token budget reset", extra={"tokens_used_yesterday": self._used})
            self._day = current
            self._used = 0

    @property
    def used(self) -> int:
        """Tokens counted so far today."""
        self._roll_over()
        return self._used

    def record(self, tokens: int) -> None:
        """Add tokens used by one model call (negative values are ignored)."""
        self._roll_over()
        self._used += max(0, tokens)
        limit = self._limit_getter()
        if limit and self._used >= limit:
            logger.warning("Daily token budget reached", extra={"tokens_used": self._used, "token_budget": limit})

    def is_exhausted(self) -> bool:
        """True when a limit is set and today's usage has reached it."""
        limit = self._limit_getter()
        return bool(limit) and self.used >= limit

    def reset(self) -> None:
        """Clear today's count (used by tests and after a manual review)."""
        self._day = self._today()
        self._used = 0


token_budget = DailyTokenBudget(lambda: settings.chat_daily_token_budget)


def chat_unavailable_reason() -> str | None:
    """Why model calls are switched off right now, or None if they are allowed."""
    if not settings.chat_enabled:
        return "disabled"
    if token_budget.is_exhausted():
        return "budget"
    return None


def is_chat_available() -> bool:
    """True when the chatbot may call the model."""
    return chat_unavailable_reason() is None
