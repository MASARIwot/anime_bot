from __future__ import annotations

import asyncio
from unittest.mock import patch

import aiohttp
import pytest

from tests.yuko.fakes import FakeGenshinCatalog, FakeIntent, FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.domain.franchise import CatalogEntry
from yuko.domain.turn import ReplyDraft
from yuko.integrations.franchise import CatalogRegistry, extract_catalog_query, slugify_entity
from yuko.integrations.genshin import MATCH_KEYWORDS, GenshinDevClient
from yuko.repositories.users import PostgresUserRepository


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
        raise aiohttp.ServerTimeoutError("slow genshin")

    async def __aexit__(self, *args):
        return False


class _ScriptedSession:
    """Return canned JSON by URL suffix."""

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


def test_slugify_and_query_extract() -> None:
    assert slugify_entity("Hu Tao") == "hu-tao"
    assert slugify_entity("Skyward Blade") == "skyward-blade"
    assert (
        extract_catalog_query("Yuko who is Albedo in Genshin?", franchise_keywords=MATCH_KEYWORDS)
        == "albedo"
    )
    assert extract_catalog_query("Yuko?", franchise_keywords=MATCH_KEYWORDS) is None


def test_genshin_matches_franchise_keywords() -> None:
    client = GenshinDevClient()
    assert client.matches("любиш genshin?")
    assert client.matches("геншин скрін")
    assert not client.matches("просто матча в кафе")


@pytest.mark.asyncio
async def test_genshin_fail_fast_does_not_block_for_minutes() -> None:
    client = GenshinDevClient(
        timeout=aiohttp.ClientTimeout(total=0.2, connect=0.1, sock_read=0.1),
        max_attempts=2,
        retry_delay=0.05,
    )
    started = asyncio.get_running_loop().time()
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _SlowSession):
        result = await client.search("Albedo")
    elapsed = asyncio.get_running_loop().time() - started
    assert result is None
    assert elapsed < 2.0


@pytest.mark.asyncio
async def test_genshin_search_character_and_weapon() -> None:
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
                "description": "A genius known as the Kreideprinz.",
            },
        ),
        "/weapons/skyward-blade?lang=en": (
            200,
            {
                "name": "Skyward Blade",
                "type": "Sword",
                "rarity": 5,
                "baseAttack": 44,
                "subStat": "Energy Recharge",
                "passiveName": "Sky-Piercing Fang",
                "passiveDesc": "CRIT Rate increased by 4%.",
                "location": "Gacha",
            },
        ),
    }
    client = GenshinDevClient(base_url="https://genshin.test")
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        character = await client.search("Albedo")
        weapon = await client.search("Skyward Blade", kinds=("weapons",))
    assert character is not None
    assert character.name == "Albedo"
    assert character.attribute("Element") == "Geo"
    assert character.image_url.endswith("/characters/albedo/card")
    assert "Kreideprinz" in client.format_context(character) or "Geo" in client.format_context(character)
    assert weapon is not None
    assert weapon.name == "Skyward Blade"
    assert weapon.kind == "weapon"


@pytest.mark.asyncio
async def test_genshin_entry_cache_avoids_second_network_call() -> None:
    calls: list[str] = []

    class _CountingSession(_ScriptedSession):
        def get(self, url: str):
            calls.append(url)
            return _ScriptedResponse(url, self.responses)

    _CountingSession.responses = {
        "/characters/albedo?lang=en": (
            200,
            {
                "name": "Albedo",
                "vision": "Geo",
                "weapon": "Sword",
                "description": "Chief Alchemist.",
            },
        ),
    }
    client = GenshinDevClient(base_url="https://genshin.test")
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _CountingSession):
        first = await client.get("characters", "albedo")
        second = await client.get("characters", "albedo")
    assert first is not None and second is not None
    assert first.name == second.name == "Albedo"
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_catalog_registry_prefers_matching_franchise() -> None:
    genshin = FakeGenshinCatalog()
    other = FakeGenshinCatalog(
        CatalogEntry(
            franchise_id="other",
            kind="character",
            entity_id="albedo",
            name="Wrong Albedo",
            summary="nope",
        )
    )
    other.franchise_id = "other"
    other.matches = lambda text: False  # type: ignore[method-assign]
    registry = CatalogRegistry((other, genshin))
    hit = await registry.search("Albedo", text_hint="genshin albedo?")
    assert hit is not None
    assert hit.name == "Albedo"
    assert hit.franchise_id == "genshin"


@pytest.mark.asyncio
async def test_turn_game_search_injects_franchise_context(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="game_search", query="Albedo"),
        reply=FakeReply(ReplyDraft(text="Альбедо — гео алхімік.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="Yuko who is Albedo in Genshin?"))
    assert result.kind == "reply"
    assert catalog.calls == ["Albedo"]
    assert "Albedo" in reply.last_user_text
    assert "Genshin Impact" in reply.last_user_text
    assert "Geo" in reply.last_user_text


@pytest.mark.asyncio
async def test_turn_game_search_honest_miss(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog(miss=True)
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="game_search", query="Nobody"),
        reply=FakeReply(ReplyDraft(text="Не знайшла.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="Yuko genshin who is Nobody?"))
    assert result.kind == "reply"
    assert "returned nothing" in reply.last_user_text


@pytest.mark.asyncio
async def test_vision_path_leans_on_genshin_context(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog()
    turns, reply, intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Схоже на Альбедо.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
    )
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="Yuko what is this genshin screenshot of Albedo?",
            media_kind="photo",
            media_bytes=b"fake-image",
            media_mime="image/jpeg",
        )
    )
    assert result.kind == "reply"
    assert intent.calls == 0  # vision short-circuit before classifier
    assert reply.last_images == (b"fake-image",)
    assert "sharing media" in reply.last_user_text
    assert "Albedo" in reply.last_user_text


@pytest.mark.asyncio
async def test_keyword_fallback_routes_genshin_chatter_to_game_search(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Так, Альбедо.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Yuko tell me about Albedo in genshin")
    )
    assert result.kind == "reply"
    assert catalog.calls
    assert "Albedo" in reply.last_user_text
