"""The visitor's IP address, for per-visitor rate limits, behind a proxy.

Behind a hosting proxy (Render), the TCP peer is the proxy, so every visitor
would share one rate-limit bucket. Proxy headers fix that, but only the parts
a trusted proxy wrote may be believed:

- ``X-Forwarded-For`` grows left to right ("client, proxy1, proxy2"). The
  left end is whatever the client sent, so it can be faked. The entry
  written by your own edge is a fixed number of hops from the RIGHT:
  ``TRUSTED_PROXY_HOPS`` picks it (1 = the last entry).
- A single header that the edge always overwrites (e.g. Cloudflare's
  ``CF-Connecting-IP``) can be named in ``CLIENT_IP_HEADER`` instead. Only do
  this if every request passes through that edge, or clients could set it.

With neither configured, the TCP peer address is used (the old behaviour).
Nothing here logs IP addresses; ``log_proxy_headers_once`` reports only which
proxy headers arrive and how many hops they carry, so you can choose the
setting from your production logs.
"""

from __future__ import annotations

import ipaddress
import logging

from starlette.requests import Request

from app.core.config import settings

logger = logging.getLogger("webpf")

UNKNOWN_CLIENT = "unknown"
# Headers worth reporting when choosing a setting (names only are logged).
PROXY_HEADER_NAMES = (
    "x-forwarded-for",
    "x-real-ip",
    "true-client-ip",
    "cf-connecting-ip",
    "forwarded",
    "x-forwarded-proto",
)
_reported = False


def parse_ip(value: str | None) -> str | None:
    """The normalised IP in ``value`` (IPv4 or IPv6, optional port on IPv4), or None if it isn't one."""
    if not value:
        return None
    candidate = value.strip().strip('"')
    if candidate.startswith("[") and "]" in candidate:  # "[2001:db8::1]:443"
        candidate = candidate[1 : candidate.index("]")]
    elif candidate.count(":") == 1:  # "203.0.113.7:51234"
        candidate = candidate.split(":", 1)[0]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def forwarded_for_entries(request: Request) -> list[str]:
    """All X-Forwarded-For entries, left to right, across repeated headers."""
    return [
        entry.strip()
        for header in request.headers.getlist("x-forwarded-for")
        for entry in header.split(",")
        if entry.strip()
    ]


def ip_from_trusted_header(request: Request, header: str) -> str | None:
    """The IP in a single edge-set header, if configured and valid."""
    return parse_ip(request.headers.get(header)) if header else None


def ip_from_forwarded_for(request: Request, hops: int) -> str | None:
    """The X-Forwarded-For entry ``hops`` places from the right (written by the trusted proxy)."""
    if hops < 1:
        return None
    entries = forwarded_for_entries(request)
    return parse_ip(entries[-hops]) if len(entries) >= hops else None


def peer_ip(request: Request) -> str:
    """The TCP peer's address (the proxy itself, when there is one)."""
    return request.client.host if request.client else UNKNOWN_CLIENT


def resolve_client_ip(request: Request, header: str, hops: int) -> str:
    """Client IP by the configured rule: trusted header, then X-Forwarded-For hop, then the peer."""
    return ip_from_trusted_header(request, header) or ip_from_forwarded_for(request, hops) or peer_ip(request)


def describe_proxy_headers(request: Request) -> dict[str, object]:
    """Which proxy headers arrived and how many X-Forwarded-For hops, without any address."""
    peer = parse_ip(peer_ip(request))
    return {
        "proxy_headers": [name for name in PROXY_HEADER_NAMES if name in request.headers],
        "forwarded_for_hops": len(forwarded_for_entries(request)),
        "peer_is_private": bool(peer and ipaddress.ip_address(peer).is_private),
        "client_ip_header": settings.client_ip_header or None,
        "trusted_proxy_hops": settings.trusted_proxy_hops,
    }


def log_proxy_headers_once(request: Request) -> None:
    """Log the proxy-header picture for the first rate-limited request after startup."""
    global _reported
    if _reported:
        return
    _reported = True
    logger.info("Client IP setup check (no addresses logged)", extra=describe_proxy_headers(request))


def warn_if_visitors_share_limits() -> None:
    """Startup warning: in production with no proxy rule, all visitors may share one rate limit."""
    is_production = settings.environment.strip().lower() == "production"
    if is_production and settings.trusted_proxy_hops == 0 and not settings.client_ip_header.strip():
        logger.warning(
            "TRUSTED_PROXY_HOPS is 0 and CLIENT_IP_HEADER is empty: behind a proxy, all visitors may share one "
            'rate limit. Set them from the "Client IP setup check" log line.'
        )


def client_ip(request: Request) -> str:
    """Rate-limit key: the visitor's IP under the configured proxy rule."""
    log_proxy_headers_once(request)
    return resolve_client_ip(request, settings.client_ip_header.strip().lower(), settings.trusted_proxy_hops)


def reset_report() -> None:
    """Allow the setup check to log again (tests)."""
    global _reported
    _reported = False
