"""Tests for finding the visitor's IP behind a proxy (app/core/client_ip.py)."""

import logging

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
