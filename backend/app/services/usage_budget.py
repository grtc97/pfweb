"""Daily model-token budgets and the chat kill switch.

``token_budget`` covers every model; ``gemini_budget`` is a second, smaller
cap for the Gemini backup, whose tokens count towards both.

A budget counts prompt + completion tokens per UTC day. Checks read an
in-memory counter, so they cost nothing. With REDIS_URL set, every recorded
amount is also added to a per-day Redis key in the background, and the day's
total is loaded back at startup: the budget survives restarts and redeploys,
and several instances converge on one shared total. If Redis is unreachable
the counter simply keeps working in memory (and a warning is logged).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime

from redis.exceptions import RedisError

from app.core.config import settings
from app.services.budget_store import BudgetStore

logger = logging.getLogger("webpf")

# Rough tokens-per-character ratio for English text, used when the provider
# does not report usage (e.g. a stream cut short).
CHARS_PER_TOKEN = 4
# Errors that mean "Redis is unavailable right now", not a bug.
STORE_ERRORS = (RedisError, OSError, TimeoutError)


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

    def __init__(
        self, limit_getter: Callable[[], int], today: Callable[[], date] = utc_today, name: str = "chat"
    ) -> None:
        self.name = name
        self._limit_getter = limit_getter
        self._today = today
        self._day = today()
        self._used = 0
        self._store: BudgetStore | None = None
        # None = no store attached; True/False = the last store call worked or failed.
        self.store_healthy: bool | None = None
        self._pending: set[asyncio.Task[None]] = set()

    def _roll_over(self) -> None:
        """Start a fresh count when the UTC day changes."""
        current = self._today()
        if current != self._day:
            logger.info("Daily token budget reset", extra={"budget": self.name, "tokens_used_yesterday": self._used})
            self._day = current
            self._used = 0

    @property
    def used(self) -> int:
        """Tokens counted so far today."""
        self._roll_over()
        return self._used

    def record(self, tokens: int) -> None:
        """Add tokens used by one model call (negative values are ignored).

        With a store attached and an event loop running, the amount is also
        persisted in the background; the caller never waits for it.
        """
        self._roll_over()
        amount = max(0, tokens)
        self._used += amount
        limit = self._limit_getter()
        if limit and self._used >= limit:
            logger.warning(
                "Daily token budget reached",
                extra={"budget": self.name, "tokens_used": self._used, "token_budget": limit},
            )
        if amount and self._store is not None:
            self._schedule_persist(self._day, amount)

    def _schedule_persist(self, day: date, amount: int) -> None:
        """Start a background write; outside an event loop (scripts, sync tests) it is skipped."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self._persist(day, amount))
        self._pending.add(task)  # keep a reference until it finishes
        task.add_done_callback(self._pending.discard)

    async def _persist(self, day: date, amount: int) -> None:
        """Add ``amount`` to the stored total and adopt the shared total if it is higher."""
        if self._store is None:
            return
        try:
            total = await self._store.add(day, amount)
        except STORE_ERRORS as exc:
            self._mark_store(False, exc)
            return
        self._mark_store(True)
        if day == self._day:
            self._used = max(self._used, total)

    async def load_from_store(self) -> None:
        """Read today's stored total (call once at startup); keeps the higher of local and stored."""
        if self._store is None:
            return
        self._roll_over()
        try:
            stored = await self._store.get(self._day)
        except STORE_ERRORS as exc:
            self._mark_store(False, exc)
            return
        self._mark_store(True)
        self._used = max(self._used, stored)
        logger.info("Loaded today's token usage from Redis", extra={"budget": self.name, "tokens_used": self._used})

    def _mark_store(self, healthy: bool, error: BaseException | None = None) -> None:
        """Track store health; log only when it changes, so an outage doesn't flood the logs."""
        if healthy and self.store_healthy is False:
            logger.info("Redis is reachable again; the token budget is persisted again")
        if not healthy and self.store_healthy is not False:
            logger.warning("Redis unavailable; counting tokens in memory only: %s", error)
        self.store_healthy = healthy

    def attach_store(self, store: BudgetStore | None) -> None:
        """Persist to ``store`` from now on (None detaches)."""
        self._store = store
        self.store_healthy = None

    async def flush(self) -> None:
        """Wait for background writes still in flight (shutdown and tests)."""
        if self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)

    def is_exhausted(self) -> bool:
        """True when a limit is set and today's usage has reached it."""
        limit = self._limit_getter()
        return bool(limit) and self.used >= limit

    def reset(self) -> None:
        """Clear today's in-memory count (used by tests and after a manual review)."""
        self._day = self._today()
        self._used = 0


token_budget = DailyTokenBudget(lambda: settings.chat_daily_token_budget)
gemini_budget = DailyTokenBudget(lambda: settings.gemini_daily_token_budget, name="gemini")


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
