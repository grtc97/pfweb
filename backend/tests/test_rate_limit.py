"""Tests for the shared rate limiter (app/core/rate_limit.py)."""

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.core.rate_limit import KEY_PREFIX, REDIS_STORAGE_OPTIONS, build_limiter, limiter_storage


def test_storage_is_memory_without_a_redis_url() -> None:
    assert limiter_storage("") == ("memory://", {})
    assert limiter_storage("   ") == ("memory://", {})


def test_storage_is_redis_with_short_timeouts() -> None:
    assert limiter_storage(" rediss://default:x@host:6379 ") == ("rediss://default:x@host:6379", REDIS_STORAGE_OPTIONS)


def _app_with(limiter_url: str) -> TestClient:
    limiter = build_limiter(limiter_url)
    app = FastAPI()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]

    @app.get("/limited")
    @limiter.limit("2/minute")
    async def limited(request: Request) -> dict[str, bool]:
        return {"ok": True}

    return TestClient(app)


def test_memory_limiter_enforces_the_limit() -> None:
    client = _app_with("")

    assert [client.get("/limited").status_code for _ in range(3)] == [200, 200, 429]


def test_unreachable_redis_falls_back_to_memory_instead_of_failing() -> None:
    # Nothing listens on port 1, so every Redis call fails at once.
    client = _app_with("redis://127.0.0.1:1")

    assert [client.get("/limited").status_code for _ in range(3)] == [200, 200, 429]


def test_redis_limiter_uses_a_key_prefix() -> None:
    assert build_limiter("redis://127.0.0.1:1")._key_prefix == KEY_PREFIX
    assert not build_limiter("")._key_prefix  # slowapi stores "no prefix" as None
