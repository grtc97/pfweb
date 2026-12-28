"""Where the daily token count is persisted, so it survives restarts and redeploys.

Redis (Upstash's free tier in production) holds one integer per UTC day,
``pfweb:tokens:<YYYY-MM-DD>`` (and ``pfweb:gemini-tokens:<YYYY-MM-DD>`` for
the Gemini backup), which expires two days later. The in-memory
counter in ``usage_budget`` stays the source for the per-request checks, so
no request ever waits on Redis; the store is written after each model call
and read once at startup.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

from redis import asyncio as redis_asyncio

# Keep a day's key a little past midnight UTC so a late write can't recreate it forever.
KEY_TTL_SECONDS = 2 * 24 * 60 * 60
DEFAULT_KEY_PREFIX = "pfweb:tokens"
# Gemini's own, smaller budget is counted separately.
GEMINI_KEY_PREFIX = "pfweb:gemini-tokens"
# Upstash is a network hop away: never let a slow Redis hold up the app.
SOCKET_TIMEOUT_SECONDS = 2.0


class BudgetStore(Protocol):
    """Persists the per-day token total."""

    async def add(self, day: date, tokens: int) -> int:
        """Add ``tokens`` to ``day``'s total and return the new total."""
        ...

    async def get(self, day: date) -> int:
        """``day``'s total (0 when nothing was recorded)."""
        ...

    async def close(self) -> None:
        """Release the connection."""
        ...


class RedisBudgetStore:
    """BudgetStore on Redis: INCRBY + EXPIRE in one round trip."""

    def __init__(self, client: redis_asyncio.Redis, prefix: str = DEFAULT_KEY_PREFIX) -> None:
        self.client = client
        self.prefix = prefix

    def with_prefix(self, prefix: str) -> RedisBudgetStore:
        """A store for another budget on the same connection (close only one of them)."""
        return type(self)(self.client, prefix)

    def key(self, day: date) -> str:
        """The Redis key for one UTC day."""
        return f"{self.prefix}:{day.isoformat()}"

    async def add(self, day: date, tokens: int) -> int:
        """Atomically add tokens and refresh the key's expiry."""
        async with self.client.pipeline(transaction=True) as pipe:
            pipe.incrby(self.key(day), tokens)
            pipe.expire(self.key(day), KEY_TTL_SECONDS)
            total, _ = await pipe.execute()
        return int(total)

    async def get(self, day: date) -> int:
        """Today's stored total, 0 if the key doesn't exist."""
        value = await self.client.get(self.key(day))
        return int(value) if value else 0

    async def close(self) -> None:
        """Close the connection pool."""
        await self.client.aclose()


def redis_budget_store_from_url(url: str) -> RedisBudgetStore:
    """A RedisBudgetStore for ``url`` (``rediss://`` for TLS, as Upstash gives it). Doesn't connect yet."""
    client = redis_asyncio.from_url(
        url,
        socket_timeout=SOCKET_TIMEOUT_SECONDS,
        socket_connect_timeout=SOCKET_TIMEOUT_SECONDS,
        decode_responses=True,
        health_check_interval=30,
    )
    return RedisBudgetStore(client)
