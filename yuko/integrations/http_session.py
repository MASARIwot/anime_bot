"""Process-scoped aiohttp session for outbound catalog / poster HTTP.

Creating a ``ClientSession`` per request pays a fresh TCP+TLS handshake and
empties the DNS / keep-alive pools. One shared session (wired at the composition
root) reuses connections across Jikan, AniList, franchise catalogs, Steam,
DuckDuckGo, Telegraph, and the image disk cache. Callers still pass per-request
timeouts and headers on ``get`` / ``post``. Optional metrics on the session
record each outbound call without blocking.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator, Mapping
from typing import Any

import aiohttp

from yuko.integrations.http_metrics import OutboundHttpSession, OutboundSampleSink

# Bounded pool: café bursts fan out to a few hosts, not hundreds of sockets.
_DEFAULT_LIMIT = 64
_DEFAULT_LIMIT_PER_HOST = 16
_DEFAULT_DNS_TTL_SECONDS = 300
_DEFAULT_KEEPALIVE_SECONDS = 30.0
_DEFAULT_TIMEOUT = aiohttp.ClientTimeout(total=10, connect=3, sock_read=8)


def create_outbound_session(
    *,
    timeout: aiohttp.ClientTimeout | None = None,
    limit: int = _DEFAULT_LIMIT,
    limit_per_host: int = _DEFAULT_LIMIT_PER_HOST,
    metrics: OutboundSampleSink | None = None,
) -> aiohttp.ClientSession | OutboundHttpSession:
    """Build a keep-alive session suitable for the bot process lifetime.

    Pass ``metrics`` to record each outbound call (counts, latency, errors)
    through the injected sink. ``record`` stays fire-and-forget.
    """
    connector = aiohttp.TCPConnector(
        limit=max(1, limit),
        limit_per_host=max(1, limit_per_host),
        ttl_dns_cache=_DEFAULT_DNS_TTL_SECONDS,
        keepalive_timeout=_DEFAULT_KEEPALIVE_SECONDS,
        enable_cleanup_closed=True,
    )
    inner = aiohttp.ClientSession(
        connector=connector,
        timeout=timeout or _DEFAULT_TIMEOUT,
        skip_auto_headers=["Accept-Encoding"],
    )
    if metrics is None:
        return inner
    return OutboundHttpSession(inner, metrics)


@asynccontextmanager
async def session_scope(
    shared: aiohttp.ClientSession | None,
    *,
    timeout: aiohttp.ClientTimeout,
    headers: Mapping[str, str] | None = None,
    session_cls: type[aiohttp.ClientSession] | None = None,
) -> AsyncIterator[aiohttp.ClientSession]:
    """Yield ``shared`` when set; otherwise open a short-lived session.

    Pass ``session_cls`` as the caller's ``aiohttp.ClientSession`` so unit tests
    that patch ``yuko.integrations.<module>.aiohttp.ClientSession`` still hit
    the ephemeral path. Production wires one shared session via
    ``create_outbound_session`` and closes it on shutdown.
    """
    if shared is not None:
        yield shared
        return
    cls = session_cls or aiohttp.ClientSession
    kwargs: dict[str, Any] = {
        "timeout": timeout,
        "skip_auto_headers": ["Accept-Encoding"],
    }
    if headers:
        kwargs["headers"] = dict(headers)
    async with cls(**kwargs) as session:
        yield session


async def close_outbound_session(session: Any | None) -> None:
    if session is None or session.closed:
        return
    await session.close()


def request_timeout_kwargs(shared: aiohttp.ClientSession | None, timeout: aiohttp.ClientTimeout) -> dict[str, Any]:
    """Attach timeout only when reusing a shared session (ephemeral already has one)."""
    if shared is not None:
        return {"timeout": timeout}
    return {}
