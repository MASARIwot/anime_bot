from __future__ import annotations

import asyncio
from unittest.mock import patch

import aiohttp
import pytest

from yuko.domain.franchise import CatalogEntry
from yuko.integrations.franchise import FallbackFranchiseCatalog
from yuko.integrations.genshin import GenshinDevClient
from yuko.integrations.gsi_fly import GsiFlyClient, _title_case_name


class _ScriptedSession:
    """Return canned JSON by URL substring."""

    responses: dict[str, tuple[int, object]] = {}

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url: str):
        return _ScriptedResponse(url, self.responses)


class _ScriptedResponse:
    def __init__(self, url: str, responses: dict[str, tuple[int, object]]) -> None:
        self._url = url
        self._responses = responses

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    @property
    def status(self) -> int:
        for key, (status, _payload) in self._responses.items():
            if key in self._url:
                return status
        return 404

    async def json(self, content_type=None):
        for key, (_status, payload) in self._responses.items():
            if key in self._url:
                return payload
        return {"error": "not found"}


class _SlowSession:
    def __init__(self, *args, **kwargs) -> None:
        self.timeout = kwargs.get("timeout") or aiohttp.ClientTimeout()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url):
        return _SlowResponse(self.timeout)


class _SlowResponse:
    def __init__(self, timeout: aiohttp.ClientTimeout) -> None:
        self._timeout = timeout

    async def __aenter__(self):
        delay = float(self._timeout.total or 30)
        await asyncio.sleep(delay + 0.05)
        raise aiohttp.ServerTimeoutError("slow gsi")

    async def __aexit__(self, *args):
        return False


def test_title_case_name_for_case_sensitive_search() -> None:
    assert _title_case_name("hu tao") == "Hu Tao"
    assert _title_case_name("albedo") == "Albedo"
    assert _title_case_name("hu-tao") == "Hu Tao"


def test_gsi_fly_matches_franchise_keywords() -> None:
    client = GsiFlyClient()
    assert client.matches("любиш genshin?")
    assert client.matches("геншин скрін")
    assert not client.matches("просто матча в кафе")


@pytest.mark.asyncio
async def test_gsi_fly_search_by_name_and_detail() -> None:
    _ScriptedSession.responses = {
        "/characters/search?name=Hu%20Tao": (
            200,
            {
                "page": 1,
                "results": [
                    {
                        "id": 30,
                        "name": "Hu Tao",
                        "rarity": "5_star",
                        "weapon": "Polearm",
                        "vision": "Pyro",
                        "wiki_url": "https://genshin-impact.fandom.com/wiki/Hu_Tao",
                    }
                ],
                "total_results": 1,
                "total_pages": 1,
            },
        ),
        "/characters/30/media": (
            200,
            {
                "result": {
                    "artwork": ["https://cdn.example.test/hutao.png"],
                    "videos": ["https://youtu.be/dc3eD6C6Gbk"],
                    "character": {"id": 30, "name": "Hu Tao"},
                }
            },
        ),
        "/characters/30": (
            200,
            {
                "result": {
                    "id": 30,
                    "name": "Hu Tao",
                    "title": ["Fragrance in Thaw"],
                    "rarity": "5_star",
                    "weapon": "Polearm",
                    "vision": "Pyro",
                    "constellation": "Papilio Charontis",
                    "region": ["Liyue"],
                    "affiliation": ["Wangsheng Funeral Parlor"],
                    "birthday": "July 15th",
                    "wiki_url": "https://genshin-impact.fandom.com/wiki/Hu_Tao",
                }
            },
        ),
    }
    client = GsiFlyClient(base_url="https://gsi.test")
    with patch("yuko.integrations.gsi_fly.aiohttp.ClientSession", _ScriptedSession):
        # Lowercase chatter — client title-cases for the case-sensitive API.
        entry = await client.search("hu tao")
    assert entry is not None
    assert entry.name == "Hu Tao"
    assert entry.entity_id == "30"
    assert entry.attribute("Element") == "Pyro"
    assert entry.attribute("Rarity") == "5"
    assert entry.attribute("Nation") == "Liyue"
    assert entry.image_url == "https://cdn.example.test/hutao.png"
    assert "Hu_Tao" in (entry.source_url or "")
    assert "Papilio Charontis" in client.format_context(entry)


@pytest.mark.asyncio
async def test_gsi_fly_index_fallback_when_search_misses() -> None:
    _ScriptedSession.responses = {
        "/characters/search?name=Amber": (200, {"page": 1, "results": [], "total_results": 0}),
        "/characters/search?name=amber": (200, {"page": 1, "results": [], "total_results": 0}),
        "/characters?page=1": (
            200,
            {
                "page": 1,
                "results": [
                    {"id": 1, "name": "Amber", "rarity": "4_star", "weapon": "Bow", "vision": "Pyro"},
                    {"id": 2, "name": "Barbara", "rarity": "4_star", "weapon": "Catalyst", "vision": "Hydro"},
                ],
                "total_pages": 1,
                "total_results": 2,
            },
        ),
        "/characters/1/media": (200, {"result": {"artwork": []}}),
        "/characters/1": (
            200,
            {
                "result": {
                    "id": 1,
                    "name": "Amber",
                    "title": ["Outrider"],
                    "rarity": "4_star",
                    "weapon": "Bow",
                    "vision": "Pyro",
                    "region": ["Mondstadt"],
                    "wiki_url": "https://genshin-impact.fandom.com/wiki/Amber",
                }
            },
        ),
    }
    client = GsiFlyClient(base_url="https://gsi.test")
    with patch("yuko.integrations.gsi_fly.aiohttp.ClientSession", _ScriptedSession):
        entry = await client.search("amber")
    assert entry is not None
    assert entry.name == "Amber"
    assert entry.entity_id == "1"


@pytest.mark.asyncio
async def test_gsi_fly_skips_weapons_kind() -> None:
    client = GsiFlyClient(base_url="https://gsi.test")
    with patch("yuko.integrations.gsi_fly.aiohttp.ClientSession", _ScriptedSession):
        assert await client.search("Skyward Blade", kinds=("weapons",)) is None


@pytest.mark.asyncio
async def test_gsi_fly_fail_fast_does_not_block_for_minutes() -> None:
    client = GsiFlyClient(
        timeout=aiohttp.ClientTimeout(total=0.2, connect=0.1, sock_read=0.1),
        max_attempts=2,
        retry_delay=0.05,
    )
    started = asyncio.get_running_loop().time()
    with patch("yuko.integrations.gsi_fly.aiohttp.ClientSession", _SlowSession):
        result = await client.search("Albedo")
    elapsed = asyncio.get_running_loop().time() - started
    assert result is None
    assert elapsed < 2.0


@pytest.mark.asyncio
async def test_gsi_fly_entry_cache_avoids_second_network_call() -> None:
    calls: list[str] = []

    class _CountingSession(_ScriptedSession):
        def get(self, url: str):
            calls.append(url)
            return _ScriptedResponse(url, self.responses)

    _CountingSession.responses = {
        "/characters/29/media": (200, {"result": {}}),
        "/characters/29": (
            200,
            {
                "result": {
                    "id": 29,
                    "name": "Albedo",
                    "vision": "Geo",
                    "weapon": "Sword",
                    "rarity": "5_star",
                    "title": ["Kreideprinz"],
                    "region": ["Mondstadt"],
                }
            },
        ),
    }
    client = GsiFlyClient(base_url="https://gsi.test")
    with patch("yuko.integrations.gsi_fly.aiohttp.ClientSession", _CountingSession):
        first = await client.get("characters", "29")
        second = await client.get("characters", "29")
    assert first is not None and second is not None
    assert first.name == second.name == "Albedo"
    # detail + media once each
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_fallback_prefers_gsi_fly_then_genshin_dev() -> None:
    calls: list[str] = []

    class _RoutedSession(_ScriptedSession):
        """One shared aiohttp.ClientSession patch; route by host.

        gsi_fly and genshin both `import aiohttp`, so patching
        `….aiohttp.ClientSession` twice would overwrite the same object.
        """

        gsi_responses: dict[str, tuple[int, object]] = {}
        genshin_responses: dict[str, tuple[int, object]] = {}

        def get(self, url: str):
            if "gsi.test" in url:
                calls.append(f"gsi:{url}")
                return _ScriptedResponse(url, self.gsi_responses)
            calls.append(f"genshin:{url}")
            return _ScriptedResponse(url, self.genshin_responses)

    _RoutedSession.gsi_responses = {
        "/characters/search?name=Albedo": (
            200,
            {
                "page": 1,
                "results": [{"id": 29, "name": "Albedo", "vision": "Geo", "weapon": "Sword"}],
                "total_results": 1,
            },
        ),
        "/characters/29/media": (200, {"result": {}}),
        "/characters/29": (
            200,
            {
                "result": {
                    "id": 29,
                    "name": "Albedo",
                    "vision": "Geo",
                    "weapon": "Sword",
                    "rarity": "5_star",
                    "title": ["Kreideprinz"],
                    "region": ["Mondstadt"],
                }
            },
        ),
    }
    _RoutedSession.genshin_responses = {
        "/characters/albedo?lang=en": (
            200,
            {"name": "Albedo", "vision": "Geo", "weapon": "Sword", "description": "should not win"},
        ),
    }
    chain = FallbackFranchiseCatalog(
        (
            GsiFlyClient(base_url="https://gsi.test"),
            GenshinDevClient(base_url="https://genshin.test"),
        )
    )
    with patch("aiohttp.ClientSession", _RoutedSession):
        hit = await chain.search("Albedo")
    assert hit is not None
    assert hit.entity_id == "29"
    assert any(c.startswith("gsi:") for c in calls)
    assert not any(c.startswith("genshin:") for c in calls)


@pytest.mark.asyncio
async def test_fallback_uses_genshin_dev_when_gsi_misses() -> None:
    class _RoutedSession(_ScriptedSession):
        gsi_responses: dict[str, tuple[int, object]] = {}
        genshin_responses: dict[str, tuple[int, object]] = {}

        def get(self, url: str):
            if "gsi.test" in url:
                return _ScriptedResponse(url, self.gsi_responses)
            return _ScriptedResponse(url, self.genshin_responses)

    _RoutedSession.gsi_responses = {
        "/characters/search?name=Furina": (200, {"page": 1, "results": [], "total_results": 0}),
        "/characters/search?name=furina": (200, {"page": 1, "results": [], "total_results": 0}),
        "/characters?page=1": (200, {"page": 1, "results": [], "total_pages": 1, "total_results": 0}),
    }
    _RoutedSession.genshin_responses = {
        "/characters/furina?lang=en": (
            200,
            {
                "name": "Furina",
                "title": "Regina of All Waters",
                "vision": "Hydro",
                "weapon": "Sword",
                "nation": "Fontaine",
                "rarity": 5,
                "description": "Hydro Archon.",
            },
        ),
    }
    chain = FallbackFranchiseCatalog(
        (
            GsiFlyClient(base_url="https://gsi.test"),
            GenshinDevClient(base_url="https://genshin.test"),
        )
    )
    with patch("aiohttp.ClientSession", _RoutedSession):
        hit = await chain.search("Furina")
    assert hit is not None
    assert hit.name == "Furina"
    assert hit.entity_id == "furina"
    assert hit.attribute("Element") == "Hydro"


@pytest.mark.asyncio
async def test_fallback_empty_providers_raises() -> None:
    with pytest.raises(ValueError):
        FallbackFranchiseCatalog(())


def test_fallback_identity_from_primary() -> None:
    primary = GsiFlyClient()
    secondary = GenshinDevClient()
    chain = FallbackFranchiseCatalog((primary, secondary))
    assert chain.franchise_id == "genshin"
    assert chain.display_name == "Genshin Impact"
    assert chain.matches("genshin albedo")
    entry = CatalogEntry(
        franchise_id="genshin",
        kind="character",
        entity_id="1",
        name="Amber",
        summary="Outrider",
        attributes={"Element": "Pyro"},
    )
    assert "Amber" in chain.format_context(entry)
    assert "sharing media" in chain.vision_hint()
