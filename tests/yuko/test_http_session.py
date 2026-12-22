"""Shared outbound aiohttp session — reuse, scope, and client wiring."""

from __future__ import annotations

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from yuko.integrations.anilist import AniListClient
from yuko.integrations.http_metrics import OutboundHttpSession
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
async def test_create_outbound_session_with_metrics_keeps_pool() -> None:
    class _Sink:
        def record(self, name: str, duration_ms: float, *, ok: bool = True) -> None:
            return None

    session = create_outbound_session(limit=8, limit_per_host=4, metrics=_Sink())
    try:
        assert isinstance(session, OutboundHttpSession)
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
async def test_anilist_uses_shared_session_not_ephemeral() -> None:
    shared = MagicMock()

    response = MagicMock()
    response.status = 200
    response.json = AsyncMock(return_value={"data": {"Page": {"media": []}}})

    @asynccontextmanager
    async def _post(*args, **kwargs):
        yield response

    shared.post = _post

    client = AniListClient(endpoint="https://anilist.test/graphql", session=shared, max_attempts=1)
    with patch("aiohttp.ClientSession") as ctor:
        data = await client._graphql("query { Page { media { id } } }", {}, "test")
        ctor.assert_not_called()

    assert data == {"data": {"Page": {"media": []}}}


@pytest.mark.asyncio
async def test_close_outbound_session_is_idempotent() -> None:
    session = create_outbound_session()
    await close_outbound_session(session)
    await close_outbound_session(session)
    await close_outbound_session(None)


@pytest.mark.asyncio
async def test_steam_and_ddg_reuse_shared_session() -> None:
    from yuko.integrations.steam import SteamStoreClient
    from yuko.integrations.web_search import DuckDuckGoSearch

    shared = MagicMock()
    response = MagicMock()
    response.status = 200
    response.json = AsyncMock(return_value={"items": []})
    response.raise_for_status = MagicMock()
    response.text = AsyncMock(return_value="")

    @asynccontextmanager
    async def _get(*args, **kwargs):
        yield response

    shared.get = _get
    steam = SteamStoreClient(base_url="https://store.example", session=shared, max_attempts=1)
    with patch("aiohttp.ClientSession") as ctor:
        await steam._get_json("/api/storesearch/?term=x", "search")
        ctor.assert_not_called()

    ddg = DuckDuckGoSearch(session=shared)
    with patch("aiohttp.ClientSession") as ctor:
        await ddg._instant("test", 1)
        ctor.assert_not_called()


@pytest.mark.asyncio
async def test_gallery40k_reuses_shared_session() -> None:
    from yuko.integrations.gallery40k import Gallery40kImageClient

    shared = MagicMock()
    response = MagicMock()
    response.status = 200
    response.json = AsyncMock(return_value=[])

    @asynccontextmanager
    async def _get(*args, **kwargs):
        yield response

    shared.get = _get
    client = Gallery40kImageClient(api_base="https://40k.example/wp-json/wp/v2", session=shared)
    with patch("aiohttp.ClientSession") as ctor:
        rows = await client._search_media("Guilliman")
        ctor.assert_not_called()
    assert rows == []
