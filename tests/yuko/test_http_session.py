"""Shared outbound aiohttp session — reuse, scope, and client wiring."""

from __future__ import annotations

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from yuko.integrations.anime import JikanClient
from yuko.integrations.http_session import (
    close_outbound_session,
    create_outbound_session,
    session_scope,
)


@pytest.mark.asyncio
async def test_create_outbound_session_has_pooled_connector() -> None:
    session = create_outbound_session(limit=8, limit_per_host=4)
    try:
        assert isinstance(session, aiohttp.ClientSession)
        assert not session.closed
        assert isinstance(session.connector, aiohttp.TCPConnector)
        assert session.connector.limit == 8
        assert session.connector.limit_per_host == 4
    finally:
        await close_outbound_session(session)
        assert session.closed


@pytest.mark.asyncio
async def test_session_scope_reuses_shared_without_closing() -> None:
    shared = create_outbound_session()
    try:
        async with session_scope(shared, timeout=aiohttp.ClientTimeout(total=1)) as yielded:
            assert yielded is shared
        assert not shared.closed
    finally:
        await close_outbound_session(shared)


@pytest.mark.asyncio
async def test_session_scope_opens_ephemeral_when_unshared() -> None:
    timeout = aiohttp.ClientTimeout(total=1)
    opened: list[object] = []

    class FakeSession:
        def __init__(self, *args, **kwargs):
            self.closed = False
            opened.append(self)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            self.closed = True

    async with session_scope(
        None, timeout=timeout, session_cls=FakeSession  # type: ignore[arg-type]
    ) as ephemeral:
        assert ephemeral in opened
        assert not ephemeral.closed
    assert opened[0].closed


@pytest.mark.asyncio
async def test_jikan_uses_shared_session_not_ephemeral() -> None:
    shared = MagicMock()

    response = MagicMock()
    response.status = 200
    response.json = AsyncMock(return_value={"data": []})

    @asynccontextmanager
    async def _get(*args, **kwargs):
        yield response

    shared.get = _get

    client = JikanClient(session=shared, max_attempts=1)
    with patch("aiohttp.ClientSession") as ctor:
        data = await client._get_json("https://example.test/v4/anime", "test")
        ctor.assert_not_called()

    assert data == {"data": []}


@pytest.mark.asyncio
async def test_close_outbound_session_is_idempotent() -> None:
    session = create_outbound_session()
    await close_outbound_session(session)
    await close_outbound_session(session)
    await close_outbound_session(None)
