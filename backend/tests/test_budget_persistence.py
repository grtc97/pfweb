"""Tests for persisting the daily token budget in Redis (offline: a fake Redis client).

Covers app/services/budget_store.py, the store hooks in usage_budget.py, the
startup wiring in app/main.py and the Redis fields of /api/health.
"""

import logging
from datetime import date

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app import main as main_module
from app.api.routes import health as health_route
from app.services.budget_store import GEMINI_KEY_PREFIX, KEY_TTL_SECONDS, RedisBudgetStore, redis_budget_store_from_url
from app.services.usage_budget import DailyTokenBudget

DAY = date(2026, 12, 12)


class FakeRedis:
    """Just enough of redis.asyncio.Redis for RedisBudgetStore; can be told to fail."""

    def __init__(self, fail: bool = False) -> None:
        self.data: dict[str, int] = {}
        self.ttl: dict[str, int] = {}
        self.fail = fail
        self.closed = False

    def pipeline(self, transaction: bool = True) -> "FakePipeline":
        return FakePipeline(self)

    async def get(self, key: str) -> str | None:
        if self.fail:
            raise RedisConnectionError("down")
        return str(self.data[key]) if key in self.data else None

    async def aclose(self) -> None:
        self.closed = True


class FakePipeline:
    def __init__(self, redis: FakeRedis) -> None:
        self.redis = redis
        self.ops: list[tuple[str, str, int]] = []

    async def __aenter__(self) -> "FakePipeline":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    def incrby(self, key: str, amount: int) -> None:
        self.ops.append(("incrby", key, amount))

    def expire(self, key: str, seconds: int) -> None:
        self.ops.append(("expire", key, seconds))

    async def execute(self) -> list[object]:
        if self.redis.fail:
            raise RedisConnectionError("down")
        results: list[object] = []
        for op, key, value in self.ops:
            if op == "incrby":
                self.redis.data[key] = self.redis.data.get(key, 0) + value
                results.append(self.redis.data[key])
            else:
                self.redis.ttl[key] = value
                results.append(True)
        return results


def _budget(store: RedisBudgetStore | None = None) -> DailyTokenBudget:
    budget = DailyTokenBudget(lambda: 1000, today=lambda: DAY)
    budget.attach_store(store)
    return budget


# --- the store -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_store_adds_per_day_with_an_expiry() -> None:
    redis = FakeRedis()
    store = RedisBudgetStore(redis)  # type: ignore[arg-type]

    assert await store.add(DAY, 40) == 40
    assert await store.add(DAY, 2) == 42
    assert await store.get(DAY) == 42
    assert await store.get(date(2026, 12, 13)) == 0
    assert redis.ttl["pfweb:tokens:2026-12-12"] == KEY_TTL_SECONDS
    await store.close()
    assert redis.closed


def test_store_from_url_does_not_connect() -> None:
    store = redis_budget_store_from_url("rediss://default:secret@example.upstash.io:6379")

    assert store.key(DAY) == "pfweb:tokens:2026-12-12"


# --- the budget with a store ---------------------------------------------------


@pytest.mark.asyncio
async def test_recorded_tokens_are_persisted_in_the_background() -> None:
    redis = FakeRedis()
    budget = _budget(RedisBudgetStore(redis))  # type: ignore[arg-type]

    budget.record(30)
    budget.record(0)  # nothing to persist
    await budget.flush()

    assert redis.data == {"pfweb:tokens:2026-12-12": 30}
    assert budget.store_healthy is True


@pytest.mark.asyncio
async def test_a_higher_shared_total_is_adopted() -> None:
    redis = FakeRedis()
    redis.data["pfweb:tokens:2026-12-12"] = 500  # e.g. written before a restart or by another instance
    budget = _budget(RedisBudgetStore(redis))  # type: ignore[arg-type]

    budget.record(10)
    await budget.flush()

    assert budget.used == 510


@pytest.mark.asyncio
async def test_startup_load_restores_the_day_total() -> None:
    redis = FakeRedis()
    redis.data["pfweb:tokens:2026-12-12"] = 950
    budget = _budget(RedisBudgetStore(redis))  # type: ignore[arg-type]

    await budget.load_from_store()

    assert budget.used == 950
    budget.record(60)
    assert budget.is_exhausted()  # the limit of 1000 now counts the tokens used before the restart


@pytest.mark.asyncio
async def test_redis_outage_keeps_counting_in_memory_and_logs_once(caplog: pytest.LogCaptureFixture) -> None:
    redis = FakeRedis(fail=True)
    budget = _budget(RedisBudgetStore(redis))  # type: ignore[arg-type]

    with caplog.at_level(logging.WARNING, logger="webpf"):
        await budget.load_from_store()
        budget.record(20)
        budget.record(30)
        await budget.flush()

    assert budget.used == 50
    assert budget.store_healthy is False
    assert caplog.text.count("Redis unavailable") == 1

    redis.fail = False
    with caplog.at_level(logging.INFO, logger="webpf"):
        budget.record(5)
        await budget.flush()
    assert budget.store_healthy is True
    assert "reachable again" in caplog.text


@pytest.mark.asyncio
async def test_a_write_for_yesterday_does_not_change_today() -> None:
    redis = FakeRedis()
    budget = _budget(RedisBudgetStore(redis))  # type: ignore[arg-type]

    await budget._persist(date(2026, 12, 11), 400)

    assert budget.used == 0


def test_without_an_event_loop_nothing_is_persisted() -> None:
    redis = FakeRedis()
    budget = _budget(RedisBudgetStore(redis))  # type: ignore[arg-type]

    budget.record(25)

    assert budget.used == 25
    assert redis.data == {}


@pytest.mark.asyncio
async def test_without_a_store_the_budget_is_memory_only() -> None:
    budget = _budget(None)

    budget.record(5)
    await budget.load_from_store()
    await budget._persist(DAY, 5)
    await budget.flush()

    assert budget.used == 5
    assert budget.store_healthy is None


# --- startup wiring and health -------------------------------------------------


@pytest.mark.asyncio
async def test_no_redis_url_means_no_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main_module.settings, "redis_url", "")

    assert await main_module.connect_budget_store() is None


@pytest.mark.asyncio
async def test_startup_connects_the_store_and_loads_today(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    store = RedisBudgetStore(redis)  # type: ignore[arg-type]
    budget = _budget()
    monkeypatch.setattr(main_module.settings, "redis_url", "rediss://example")
    monkeypatch.setattr(main_module, "redis_budget_store_from_url", lambda _url: store)
    monkeypatch.setattr(main_module, "token_budget", budget)

    assert await main_module.connect_budget_store() is store
    assert budget.store_healthy is True


@pytest.mark.asyncio
async def test_startup_does_not_hang_on_a_slow_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    class SlowStore(RedisBudgetStore):
        async def get(self, day: date) -> int:
            await asyncio.sleep(5)
            return 0

    budget = _budget()
    monkeypatch.setattr(main_module.settings, "redis_url", "rediss://example")
    monkeypatch.setattr(main_module, "redis_budget_store_from_url", lambda _url: SlowStore(FakeRedis()))  # type: ignore[arg-type]
    monkeypatch.setattr(main_module, "token_budget", budget)
    monkeypatch.setattr(main_module, "REDIS_STARTUP_TIMEOUT_SECONDS", 0.01)

    assert await main_module.connect_budget_store() is not None


def test_app_lifespan_attaches_and_closes_the_store(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    budget = _budget()
    monkeypatch.setattr(main_module.settings, "redis_url", "rediss://example")
    monkeypatch.setattr(main_module.settings, "rag_enabled", False)
    monkeypatch.setattr(main_module, "redis_budget_store_from_url", lambda _url: RedisBudgetStore(redis))  # type: ignore[arg-type]
    monkeypatch.setattr(main_module, "token_budget", budget)

    with TestClient(main_module.app):
        assert budget.store_healthy is True

    assert redis.closed
    assert budget.store_healthy is None  # detached at shutdown


@pytest.mark.asyncio
async def test_gemini_budget_uses_its_own_key_on_the_same_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    redis.data = {"pfweb:tokens:2026-12-12": 500, "pfweb:gemini-tokens:2026-12-12": 70}
    chat, gemini = _budget(), _budget()
    monkeypatch.setattr(main_module.settings, "redis_url", "rediss://example")
    monkeypatch.setattr(main_module, "redis_budget_store_from_url", lambda _url: RedisBudgetStore(redis))  # type: ignore[arg-type]
    monkeypatch.setattr(main_module, "token_budget", chat)
    monkeypatch.setattr(main_module, "gemini_budget", gemini)

    await main_module.connect_budget_store()
    assert (chat.used, gemini.used) == (500, 70)  # both survive a restart

    gemini.record(5)
    await gemini.flush()

    assert redis.data == {"pfweb:tokens:2026-12-12": 500, f"{GEMINI_KEY_PREFIX}:2026-12-12": 75}
    assert redis.ttl == {f"{GEMINI_KEY_PREFIX}:2026-12-12": KEY_TTL_SECONDS}


def test_health_reports_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    budget = _budget()
    budget.store_healthy = True
    monkeypatch.setattr(health_route.settings, "redis_url", "rediss://example")
    monkeypatch.setattr(health_route, "token_budget", budget)

    payload = TestClient(main_module.app).get("/api/health").json()

    assert (payload["redis_configured"], payload["redis_ok"]) == (True, True)


def test_health_without_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health_route.settings, "redis_url", "")
    monkeypatch.setattr(health_route, "token_budget", _budget())

    payload = TestClient(main_module.app).get("/api/health").json()

    assert (payload["redis_configured"], payload["redis_ok"]) == (False, False)
