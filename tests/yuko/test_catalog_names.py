"""UA Cyrillic → Latin franchise name resolution (Genshin café traffic)."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from yuko.integrations.catalog_names import (
    CatalogNameResolver,
    default_genshin_name_resolver,
    normalize_name_key,
    title_case_latin,
    transliterate_cyrillic,
)
from yuko.integrations.franchise import FallbackFranchiseCatalog, slugify_entity
from yuko.integrations.genshin import GenshinDevClient
from yuko.integrations.gsi_fly import GsiFlyClient


def test_normalize_and_title_case() -> None:
    assert normalize_name_key("Ху Тао") == "хутао"
    assert normalize_name_key("hu-tao") == "hutao"
    assert title_case_latin("hu tao") == "Hu Tao"
    assert title_case_latin("ALBEDO") == "Albedo"


def test_transliterate_albedo_and_raiden() -> None:
    assert transliterate_cyrillic("Альбедо") == "Albedo"
    assert transliterate_cyrillic("альбедо") == "albedo"
    # UA «и» → y, so bare translit is Rayden; alias map supplies Raiden for search.
    assert transliterate_cyrillic("Райден") == "Rayden"
    assert default_genshin_name_resolver().alias("Райден") == "Raiden"
    assert transliterate_cyrillic("Albedo") is None


def test_genshin_aliases_ua_cafe_names() -> None:
    resolver = default_genshin_name_resolver()
    assert resolver.alias("Альбедо") == "Albedo"
    assert resolver.alias("ху тао") == "Hu Tao"
    assert resolver.alias("ХуТао") == "Hu Tao"
    assert resolver.alias("Чжун Лі") == "Zhongli"
    assert resolver.alias("Фуріна") == "Furina"
    assert resolver.alias("nobody") is None


def test_candidates_prefer_latin_alias_before_cyrillic() -> None:
    resolver = default_genshin_name_resolver()
    forms = resolver.candidates("Альбедо")
    assert forms[0] == "Albedo"
    assert "Альбедо" in forms
    assert resolver.latin_query("Альбедо") == "Albedo"
    assert resolver.latin_query("ху тао") == "Hu Tao"
    # Hu Tao: translit alone is enough once alias maps; slugify must not be empty.
    assert slugify_entity(resolver.latin_query("Ху Тао")) == "hu-tao"
    assert slugify_entity("Ху Тао") == ""


def test_custom_resolver_aliases_only() -> None:
    resolver = CatalogNameResolver({"тестовий": "Test Hero"})
    assert resolver.candidates("тестовий")[0] == "Test Hero"
    assert resolver.alias_count == 1


class _ScriptedSession:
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


@pytest.mark.asyncio
async def test_gsi_fly_search_cyrillic_albedo() -> None:
    _ScriptedSession.responses = {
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
    client = GsiFlyClient(base_url="https://gsi.test")
    with patch("yuko.integrations.gsi_fly.aiohttp.ClientSession", _ScriptedSession):
        entry = await client.search("Альбедо")
    assert entry is not None
    assert entry.name == "Albedo"
    assert entry.entity_id == "29"
    assert entry.attribute("Element") == "Geo"


@pytest.mark.asyncio
async def test_gsi_fly_search_cyrillic_hu_tao() -> None:
    _ScriptedSession.responses = {
        "/characters/search?name=Hu%20Tao": (
            200,
            {
                "page": 1,
                "results": [{"id": 30, "name": "Hu Tao", "vision": "Pyro", "weapon": "Polearm"}],
                "total_results": 1,
            },
        ),
        "/characters/30/media": (200, {"result": {}}),
        "/characters/30": (
            200,
            {
                "result": {
                    "id": 30,
                    "name": "Hu Tao",
                    "vision": "Pyro",
                    "weapon": "Polearm",
                    "rarity": "5_star",
                    "title": ["Fragrance in Thaw"],
                    "region": ["Liyue"],
                }
            },
        ),
    }
    client = GsiFlyClient(base_url="https://gsi.test")
    with patch("yuko.integrations.gsi_fly.aiohttp.ClientSession", _ScriptedSession):
        entry = await client.search("Ху Тао")
    assert entry is not None
    assert entry.name == "Hu Tao"
    assert entry.entity_id == "30"


@pytest.mark.asyncio
async def test_genshin_dev_search_cyrillic_albedo() -> None:
    _ScriptedSession.responses = {
        "/characters/albedo?lang=en": (
            200,
            {
                "name": "Albedo",
                "title": "Kreideprinz",
                "vision": "Geo",
                "weapon": "Sword",
                "nation": "Mondstadt",
                "rarity": 5,
                "description": "Chief Alchemist.",
            },
        ),
    }
    client = GenshinDevClient(base_url="https://genshin.test")
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        entry = await client.search("альбедо")
    assert entry is not None
    assert entry.name == "Albedo"
    assert entry.entity_id == "albedo"


@pytest.mark.asyncio
async def test_fallback_chain_cyrillic_hits_gsi_first() -> None:
    calls: list[str] = []

    class _RoutedSession(_ScriptedSession):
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
        hit = await chain.search("Альбедо")
    assert hit is not None
    assert hit.name == "Albedo"
    assert hit.entity_id == "29"
    assert any("name=Albedo" in c for c in calls)
    assert not any(c.startswith("genshin:") for c in calls)
