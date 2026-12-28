"""Tests for finding the visitor's IP behind a proxy (app/core/client_ip.py)."""

import logging
from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.core import client_ip as client_ip_module
from app.core.client_ip import (
    client_ip,
    describe_proxy_headers,
    forwarded_for_entries,
    parse_ip,
    reset_report,
    resolve_client_ip,
    warn_if_visitors_share_limits,
)
from app.core.rate_limit import build_limiter


def _request(headers: dict[str, str] | list[tuple[str, str]] | None = None, peer: str | None = "10.0.0.5") -> Request:
    """A bare request with these headers (a list allows repeated names), arriving from ``peer``."""
    pairs = list(headers.items()) if isinstance(headers, dict) else (headers or [])
    raw = [(name.lower().encode(), value.encode()) for name, value in pairs]
    return Request({"type": "http", "headers": raw, "client": (peer, 1234) if peer else None})


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("203.0.113.7", "203.0.113.7"),
        (" 203.0.113.7:51234 ", "203.0.113.7"),
        ("2001:db8::1", "2001:db8::1"),
        ("[2001:db8::1]:443", "2001:db8::1"),
        ('"198.51.100.2"', "198.51.100.2"),
        ("not-an-ip", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_ip(value: str | None, expected: str | None) -> None:
    assert parse_ip(value) == expected


def test_forwarded_for_entries_span_repeated_headers() -> None:
    request = _request([("X-Forwarded-For", "1.1.1.1, 2.2.2.2"), ("X-Forwarded-For", "3.3.3.3")])

    assert forwarded_for_entries(request) == ["1.1.1.1", "2.2.2.2", "3.3.3.3"]


def test_without_configuration_the_peer_is_used_even_with_proxy_headers() -> None:
    request = _request({"X-Forwarded-For": "6.6.6.6", "CF-Connecting-IP": "7.7.7.7"})

    assert resolve_client_ip(request, header="", hops=0) == "10.0.0.5"


def test_trusted_header_wins_when_configured() -> None:
    request = _request({"CF-Connecting-IP": "203.0.113.9", "X-Forwarded-For": "6.6.6.6"})

    assert resolve_client_ip(request, header="cf-connecting-ip", hops=1) == "203.0.113.9"


def test_forwarded_for_hop_is_counted_from_the_right() -> None:
    # The client faked "6.6.6.6"; Render's edge appended the real address last.
    request = _request({"X-Forwarded-For": "6.6.6.6, 203.0.113.50"})

    assert resolve_client_ip(request, header="", hops=1) == "203.0.113.50"
    assert resolve_client_ip(request, header="", hops=2) == "6.6.6.6"  # only if two proxies really append


def test_faking_the_left_end_cannot_change_the_key() -> None:
    honest = _request({"X-Forwarded-For": "203.0.113.50"})
    faked = _request({"X-Forwarded-For": "1.2.3.4, 5.6.7.8, 203.0.113.50"})

    assert resolve_client_ip(honest, "", 1) == resolve_client_ip(faked, "", 1) == "203.0.113.50"


@pytest.mark.parametrize(
    "headers",
    [{"CF-Connecting-IP": "garbage"}, {"X-Forwarded-For": "garbage"}, {}],
)
def test_invalid_or_missing_values_fall_back_to_the_peer(headers: dict[str, str]) -> None:
    assert resolve_client_ip(_request(headers), header="cf-connecting-ip", hops=1) == "10.0.0.5"


def test_too_few_hops_falls_back_to_the_peer() -> None:
    assert resolve_client_ip(_request({"X-Forwarded-For": "203.0.113.50"}), "", hops=2) == "10.0.0.5"


def test_no_peer_at_all() -> None:
    assert resolve_client_ip(_request({}, peer=None), "", 0) == "unknown"


def test_describe_lists_header_names_and_hops_but_no_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_ip_module.settings, "client_ip_header", "")
    monkeypatch.setattr(client_ip_module.settings, "trusted_proxy_hops", 0)
    request = _request({"X-Forwarded-For": "6.6.6.6, 203.0.113.50", "CF-Connecting-IP": "203.0.113.50"})

    report = describe_proxy_headers(request)

    assert report == {
        "proxy_headers": ["x-forwarded-for", "cf-connecting-ip"],
        "forwarded_for_hops": 2,
        "peer_is_private": True,
        "client_ip_header": None,
        "trusted_proxy_hops": 0,
    }
    assert "203.0.113.50" not in str(report)


def test_setup_check_is_logged_once(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    reset_report()
    monkeypatch.setattr(client_ip_module.settings, "trusted_proxy_hops", 1)
    monkeypatch.setattr(client_ip_module.settings, "client_ip_header", "")

    with caplog.at_level(logging.INFO, logger="webpf"):
        first = client_ip(_request({"X-Forwarded-For": "203.0.113.50"}))
        client_ip(_request({"X-Forwarded-For": "203.0.113.51"}))

    assert first == "203.0.113.50"
    assert caplog.text.count("Client IP setup check") == 1
    assert "203.0.113" not in caplog.text
    reset_report()


def test_rate_limits_are_per_visitor_behind_the_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_ip_module.settings, "trusted_proxy_hops", 1)
    monkeypatch.setattr(client_ip_module.settings, "client_ip_header", "")
    limiter = build_limiter("")
    app = FastAPI()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]

    @app.get("/limited")
    @limiter.limit("1/minute")
    async def limited(request: Request) -> dict[str, bool]:
        return {"ok": True}

    client = TestClient(app)  # every request arrives from the same "proxy" peer
    visitor_a = {"X-Forwarded-For": "203.0.113.1"}
    visitor_b = {"X-Forwarded-For": "203.0.113.2"}
    faked_a = {"X-Forwarded-For": "9.9.9.9, 203.0.113.1"}

    assert client.get("/limited", headers=visitor_a).status_code == 200
    assert client.get("/limited", headers=visitor_b).status_code == 200  # a different visitor isn't blocked
    assert client.get("/limited", headers=faked_a).status_code == 429  # a faked prefix doesn't reset A's limit


# --- the real chat endpoint behind a proxy -----------------------------------------------

VISITORS = 30


@pytest.fixture(params=["1 hop", "3 hops", "Cloudflare header"])
def proxied_chat(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., int]]:
    """Ask the real /api/chat as a visitor, for each supported proxy setup; returns the status code."""
    from app.api.routes.chat import limiter
    from app.main import app
    from app.services import openai_service

    cloudflare = request.param == "Cloudflare header"
    proxies = "" if request.param == "1 hop" else ", 172.70.0.1, 10.0.0.2"  # appended after the visitor
    monkeypatch.setattr(openai_service.settings, "chat_mode", "mock")
    monkeypatch.setattr(client_ip_module.settings, "client_ip_header", "CF-Connecting-IP" if cloudflare else "")
    monkeypatch.setattr(client_ip_module.settings, "trusted_proxy_hops", 1 if request.param == "1 hop" else 3)
    client = TestClient(app)

    def ask(visitor: str, faked: str = "") -> int:
        headers = {"X-Forwarded-For": f"{faked}, {visitor}{proxies}" if faked else f"{visitor}{proxies}"}
        if cloudflare:
            headers["CF-Connecting-IP"] = visitor  # the edge overwrites it, so it can't be faked
        return client.post("/api/chat", json={"message": "Hello there"}, headers=headers).status_code

    limiter.reset()
    yield ask
    limiter.reset()


def test_thirty_visitors_do_not_block_each_other(proxied_chat: Callable[..., int]) -> None:
    assert [proxied_chat(f"203.0.113.{number}") for number in range(1, VISITORS + 1)] == [200] * VISITORS


def test_one_visitor_over_the_limit_is_blocked_alone(proxied_chat: Callable[..., int]) -> None:
    limit = client_ip_module.settings.chat_rate_limit

    assert [proxied_chat("203.0.113.1") for _ in range(limit + 1)] == [200] * limit + [429]
    assert proxied_chat("203.0.113.2") == 200


def test_a_faked_left_most_entry_does_not_bypass_the_limit(proxied_chat: Callable[..., int]) -> None:
    limit = client_ip_module.settings.chat_rate_limit

    statuses = [proxied_chat("203.0.113.1", faked=f"9.9.9.{number}") for number in range(limit + 1)]

    assert statuses == [200] * limit + [429]


@pytest.mark.parametrize(
    ("environment", "hops", "header", "warnings"),
    [
        ("production", 0, "", 1),
        ("production", 3, "", 0),
        ("production", 0, "CF-Connecting-IP", 0),
        ("development", 0, "", 0),
    ],
)
def test_startup_warns_when_visitors_may_share_a_limit(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    environment: str,
    hops: int,
    header: str,
    warnings: int,
) -> None:
    monkeypatch.setattr(client_ip_module.settings, "environment", environment)
    monkeypatch.setattr(client_ip_module.settings, "trusted_proxy_hops", hops)
    monkeypatch.setattr(client_ip_module.settings, "client_ip_header", header)

    warn_if_visitors_share_limits()

    assert caplog.text.count("TRUSTED_PROXY_HOPS is 0") == warnings
