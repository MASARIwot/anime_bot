from __future__ import annotations

import asyncio
from datetime import datetime
from unittest.mock import patch

import aiohttp
import pytest

from tests.yuko.fakes import FakeAnime, FakeFailingAnime
from yuko.integrations.anilist import AniListClient, show_from_anilist
from yuko.integrations.anime import FallbackAnimeLookup


def test_rewrite_composition_wires_anilist_without_jikan() -> None:
    from pathlib import Path

    source = Path(__file__).resolve().parents[2] / "yuko" / "app.py"
    text = source.read_text(encoding="utf-8")
    assert "AniListClient" in text
    assert "MikaiClient" in text
    assert "FallbackAnimeLookup" in text
    assert "JikanClient" not in text
    assert "api.jikan.moe" not in text


class _SlowSession:
    def __init__(self, *args, **kwargs) -> None:
        self.timeout = kwargs.get("timeout") or aiohttp.ClientTimeout()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def post(self, url, json=None, **_kwargs):
        return _SlowResponse(self.timeout)


class _SlowResponse:
    def __init__(self, timeout: aiohttp.ClientTimeout) -> None:
        self._timeout = timeout

    async def __aenter__(self):
        delay = float(self._timeout.total or 30)
        await asyncio.sleep(delay + 0.05)
        raise aiohttp.ServerTimeoutError("slow anilist")

    async def __aexit__(self, *args):
        return False


class _OkSession:
    payload: dict

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def post(self, url, json=None, **_kwargs):
        return _OkResponse(self.payload)


class _OkResponse:
    def __init__(self, payload: dict) -> None:
        self._payload = payload
        self.status = 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self, content_type=None):
        return self._payload


def test_show_from_anilist_normalizes_score_and_html() -> None:
    show = show_from_anilist(
        {
            "id": 457,
            "idMal": 457,
            "title": {"romaji": "Mushishi", "english": "MUSHI-SHI"},
            "averageScore": 85,
            "status": "FINISHED",
            "description": "A wandering sage.<br><br>More.",
            "siteUrl": "https://anilist.co/anime/457",
            "coverImage": {"large": "https://example.test/cover.png"},
            "trailer": {"id": "abc", "site": "youtube"},
        },
        synopsis_limit=200,
    )
    assert show["title"] == "Mushishi"
    assert show["mal_id"] == 457
    assert show["score"] == 8.5
    assert show["status"] == "Finished Airing"
    assert "<br>" not in show["synopsis"]
    assert show["trailer_url"] == "https://www.youtube.com/watch?v=abc"
    assert show["source"] == "anilist"


@pytest.mark.asyncio
async def test_anilist_fail_fast_does_not_block_for_minutes() -> None:
    client = AniListClient(
        timeout=aiohttp.ClientTimeout(total=0.2, connect=0.1, sock_read=0.1),
        max_attempts=2,
        retry_delay=0.05,
    )
    started = asyncio.get_running_loop().time()
    with patch("yuko.integrations.anilist.aiohttp.ClientSession", _SlowSession):
        result = await client.search("Mushishi")
    elapsed = asyncio.get_running_loop().time() - started
    assert result is None
    assert elapsed < 2.0


@pytest.mark.asyncio
async def test_anilist_search_maps_payload() -> None:
    _OkSession.payload = {
        "data": {
            "Page": {
                "media": [
                    {
                        "id": 457,
                        "idMal": 457,
                        "title": {"romaji": "Mushishi"},
                        "averageScore": 85,
                        "status": "FINISHED",
                        "description": "Sage.",
                        "siteUrl": "https://anilist.co/anime/457",
                        "coverImage": {"large": "https://example.test/m.png"},
                        "trailer": None,
                    }
                ]
            }
        }
    }
    client = AniListClient(endpoint="https://anilist.test/graphql")
    with patch("yuko.integrations.anilist.aiohttp.ClientSession", _OkSession):
        show = await client.search("Mushishi")
    assert show is not None
    assert show["title"] == "Mushishi"
    assert show["image_url"] == "https://example.test/m.png"


@pytest.mark.asyncio
async def test_anilist_returns_stale_airing_when_refresh_times_out() -> None:
    client = AniListClient(
        timeout=aiohttp.ClientTimeout(total=0.15, connect=0.1, sock_read=0.1),
        max_attempts=2,
        retry_delay=0.02,
    )
    client._airing = [{"title": "Stale Show", "score": 9, "synopsis": "cached", "image_url": "https://x/y.jpg"}]
    client._fetched_at = datetime(2000, 1, 1)
    with patch("yuko.integrations.anilist.aiohttp.ClientSession", _SlowSession):
        shows = await client.currently_airing(limit=3)
    assert shows[0]["title"] == "Stale Show"


@pytest.mark.asyncio
async def test_anilist_search_cache_avoids_second_network_call() -> None:
    _OkSession.payload = {
        "data": {
            "Page": {
                "media": [
                    {
                        "id": 457,
                        "idMal": 457,
                        "title": {"romaji": "Mushishi"},
                        "averageScore": 87,
                        "status": "FINISHED",
                        "description": "A wandering sage.",
                        "siteUrl": "https://example.test/mushishi",
                        "coverImage": {"large": "https://example.test/mushishi.jpg"},
                        "trailer": None,
                    }
                ]
            }
        }
    }
    client = AniListClient(endpoint="https://anilist.test/graphql")
    with patch("yuko.integrations.anilist.aiohttp.ClientSession", _OkSession):
        first = await client.search("Mushishi")
    assert first is not None
    assert first["image_url"] == "https://example.test/mushishi.jpg"
    with patch("yuko.integrations.anilist.aiohttp.ClientSession", _SlowSession):
        second = await client.search("Mushishi")
    assert second == first


@pytest.mark.asyncio
async def test_fallback_uses_secondary_when_primary_misses() -> None:
    primary = FakeFailingAnime()
    secondary = FakeAnime()
    lookup = FallbackAnimeLookup((primary, secondary))
    hit = await lookup.search("Frieren")
    airing = await lookup.currently_airing(limit=3)
    assert primary.search_calls == 1
    assert primary.airing_calls == 1
    assert hit is not None
    assert hit["title"] == "Frieren"
    assert airing and airing[0]["title"] == "Frieren"


@pytest.mark.asyncio
async def test_fallback_skips_raising_provider() -> None:
    class _Boom:
        async def search(self, query: str):
            raise RuntimeError("down")

        async def currently_airing(self, limit: int = 8):
            raise RuntimeError("down")

        async def search_many(self, query: str, limit: int = 5):
            raise RuntimeError("down")

    lookup = FallbackAnimeLookup((_Boom(), FakeAnime()))
    hit = await lookup.search("Frieren")
    assert hit is not None
    assert hit["title"] == "Frieren"


@pytest.mark.asyncio
async def test_fallback_returns_none_when_all_miss() -> None:
    lookup = FallbackAnimeLookup((FakeFailingAnime(), FakeFailingAnime()))
    assert await lookup.search("Nope") is None
    assert await lookup.currently_airing() == []
