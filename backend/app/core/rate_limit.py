"""The shared per-IP rate limiter, with Redis-backed counters when REDIS_URL is set.

In memory, limits reset on every restart and each instance counts on its
own. With Redis the counters survive restarts and are shared, and slowapi's
in-memory fallback keeps limiting (per instance) if Redis becomes unreachable,
instead of failing requests.
"""

from typing import cast

from slowapi import Limiter

from app.core.client_ip import client_ip

KEY_PREFIX = "pfweb:ratelimit"
# Upstash is a network hop away; a slow Redis must not stall requests.
REDIS_STORAGE_OPTIONS = {"socket_timeout": 1, "socket_connect_timeout": 1}


def limiter_storage(redis_url: str) -> tuple[str, dict[str, float]]:
    """The slowapi storage URI and options for ``redis_url`` (memory when empty)."""
    if redis_url.strip():
        return redis_url.strip(), dict(REDIS_STORAGE_OPTIONS)
    return "memory://", {}


def build_limiter(redis_url: str) -> Limiter:
    """A Limiter keyed by the visitor's IP (see client_ip.py), storing counters in Redis when a URL is given."""
    storage_uri, options = limiter_storage(redis_url)
    use_redis = storage_uri != "memory://"
    return Limiter(
        key_func=client_ip,
        storage_uri=storage_uri,
        # slowapi types these as strings, but redis needs numeric timeouts.
        storage_options=cast("dict[str, str]", options),
        in_memory_fallback_enabled=use_redis,
        key_prefix=KEY_PREFIX if use_redis else "",
    )
