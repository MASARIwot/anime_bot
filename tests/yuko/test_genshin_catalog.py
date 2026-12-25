from __future__ import annotations

import asyncio
from unittest.mock import patch

import aiohttp
import pytest

from tests.yuko.fakes import FakeGenshinCatalog, FakeIntent, FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.domain.franchise import CatalogEntry
from yuko.domain.turn import ReplyDraft
from yuko.integrations.franchise import CatalogRegistry, FallbackFranchiseCatalog, extract_catalog_query, slugify_entity
from yuko.integrations.genshin import (
    MATCH_KEYWORDS,
    GenshinCatalogClient,
    _best_index_match,
    splash_url_for_icon,
)
from yuko.repositories.users import PostgresUserRepository


class _SlowSession:
    def __init__(self, *args, **kwargs) -> None:
        self.timeout = kwargs.get("timeout") or aiohttp.ClientTimeout()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url, **_kwargs):
        return _SlowResponse(self.timeout)

    def head(self, url, allow_redirects=True, **_kwargs):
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
    """Return canned JSON/HEAD by URL substring."""

    responses: dict[str, tuple[int, object]] = {}
    heads: dict[str, tuple[int, dict[str, str]]] = {}

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url: str, **_kwargs):
        return _ScriptedResponse(url, self.responses)

    def head(self, url: str, allow_redirects: bool = True, **_kwargs):
        return _ScriptedHead(url, self.heads)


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


class _ScriptedHead:
    def __init__(self, url: str, heads: dict[str, tuple[int, dict[str, str]]]) -> None:
        self._url = url
        self._heads = heads

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    @property
    def status(self) -> int:
        for key, (status, _headers) in self._heads.items():
            if key in self._url:
                return status
        if self._url.endswith(".png"):
            return 200
        return 404

    @property
    def headers(self) -> dict[str, str]:
        for key, (_status, headers) in self._heads.items():
            if key in self._url:
                return headers
        return {"Content-Type": "image/png", "Content-Length": "1200"}


def _avatar_index(*rows: dict) -> dict:
    items = {str(row["id"]): row for row in rows}
    return {"response": 200, "data": {"items": items}}


def _detail(payload: dict) -> dict:
    return {"response": 200, "data": payload}


_RAIDEN_ROW = {
    "id": 10000052,
    "name": "Raiden Shogun",
    "element": "Electric",
    "weaponType": "WEAPON_POLE",
    "region": "INAZUMA",
    "rank": 5,
    "icon": "UI_AvatarIcon_Shougun",
    "route": "Raiden Shogun",
}
_FURINA_ROW = {
    "id": 10000089,
    "name": "Furina",
    "element": "Water",
    "weaponType": "WEAPON_SWORD_ONE_HAND",
    "region": "FONTAINE",
    "rank": 5,
    "icon": "UI_AvatarIcon_Furina",
    "route": "Furina",
}
_ALBEDO_ROW = {
    "id": 10000038,
    "name": "Albedo",
    "element": "Rock",
    "weaponType": "WEAPON_SWORD_ONE_HAND",
    "region": "MONDSTADT",
    "rank": 5,
    "icon": "UI_AvatarIcon_Albedo",
    "route": "Albedo",
}
_YUKONG_ROW = {
    "id": 10000999,
    "name": "Yukong",
    "element": "Wind",
    "weaponType": "WEAPON_BOW",
    "region": "LIYUE",
    "rank": 4,
    "icon": "UI_AvatarIcon_Yukong",
    "route": "Yukong",
}
_DEHYA_ROW = {
    "id": 10000079,
    "name": "Dehya",
    "element": "Fire",
    "weaponType": "WEAPON_CLAYMORE",
    "region": "SUMERU",
    "rank": 5,
    "icon": "UI_AvatarIcon_Dehya",
    "route": "Dehya",
}


def test_slugify_and_query_extract() -> None:
    assert slugify_entity("Hu Tao") == "hu-tao"
    assert slugify_entity("Skyward Blade") == "skyward-blade"
    assert (
        extract_catalog_query("Yuko who is Albedo in Genshin?", franchise_keywords=MATCH_KEYWORDS)
        == "albedo"
    )
    assert extract_catalog_query("Yuko?", franchise_keywords=MATCH_KEYWORDS) is None


def test_genshin_matches_franchise_keywords() -> None:
    client = GenshinCatalogClient()
    assert client.matches("любиш genshin?")
    assert client.matches("геншин скрін")
    assert not client.matches("просто матча в кафе")


def test_splash_url_from_internal_icon_name() -> None:
    assert (
        splash_url_for_icon("UI_AvatarIcon_Shougun", asset_base="https://cdn.test/UI")
        == "https://cdn.test/UI/UI_Gacha_AvatarImg_Shougun.png"
    )


@pytest.mark.asyncio
async def test_genshin_fail_fast_does_not_block_for_minutes() -> None:
    client = GenshinCatalogClient(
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
async def test_genshin_search_raiden_and_furina_with_media() -> None:
    _ScriptedSession.responses = {
            "/avatar/10000052": (
                200,
                _detail(
                    {
                        **_RAIDEN_ROW,
                        "fetter": {
                            "title": "Plane of Euthymia",
                            "detail": "Narukami Ogosho of Inazuma.",
                            "constellation": "Imperatrix Umbrosa",
                            "native": "Inazuma City",
                        },
                    }
                ),
            ),
            "/avatar/10000089": (
                200,
                _detail(
                    {
                        **_FURINA_ROW,
                        "fetter": {
                            "title": "Endless Solo of Solitude",
                            "detail": "Focus of the stage of judgment.",
                            "constellation": "Animula Choragi",
                            "native": "Court of Fontaine",
                        },
                    }
                ),
            ),
        "/avatar": (200, _avatar_index(_RAIDEN_ROW, _FURINA_ROW, _ALBEDO_ROW)),
    }
    _ScriptedSession.heads = {}
    client = GenshinCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/assets/UI",
    )
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        raiden = await client.search("Raiden")
        furina = await client.search("Furina")
    assert raiden is not None
    assert raiden.name == "Raiden Shogun"
    assert raiden.entity_id == "10000052"
    assert raiden.attribute("Element") == "Electro"
    assert raiden.attribute("Weapon") == "Polearm"
    assert raiden.attribute("Nation") == "Inazuma"
    assert raiden.image_url == "https://yatta.test/assets/UI/UI_Gacha_AvatarImg_Shougun.png"
    assert furina is not None
    assert furina.name == "Furina"
    assert furina.attribute("Element") == "Hydro"
    assert furina.image_url == "https://yatta.test/assets/UI/UI_Gacha_AvatarImg_Furina.png"
    assert "Plane of Euthymia" in client.format_context(raiden)


def test_genshin_weapon_possessive_names_stay_distinct() -> None:
    index = [
        {"id": "1", "name": "Alley Hunter"},
        {"id": "2", "name": "Hunter's Bow"},
        {"id": "3", "name": "Fang of the Mountain King"},
        {"id": "4", "name": "King's Squire"},
    ]
    hunter = _best_index_match("Hunter", index)
    assert hunter is not None and hunter["name"] == "Alley Hunter"
    bow = _best_index_match("Hunter's Bow", index)
    assert bow is not None and bow["name"] == "Hunter's Bow"
    king = _best_index_match("King", index)
    assert king is not None and king["name"] == "Fang of the Mountain King"
    squire = _best_index_match("King's", index)
    assert squire is not None and squire["name"] == "King's Squire"


def test_genshin_index_does_not_treat_yuko_as_yukong() -> None:
    index = [_YUKONG_ROW, _FURINA_ROW]
    for query in ("юко", "Юко", "Yuko", "yuko", "Аналіз юко", "Аналіз Юко"):
        assert _best_index_match(query, index) is None
    yukong = _best_index_match("Yukong", index)
    assert yukong is not None
    assert yukong["name"] == "Yukong"
    furina = _best_index_match("Furina", index)
    assert furina is not None
    assert furina["name"] == "Furina"


@pytest.mark.asyncio
async def test_genshin_search_yuko_is_not_yukong() -> None:
    _ScriptedSession.responses = {
        "/avatar/10000999": (200, _detail({**_YUKONG_ROW, "fetter": {"title": "Sky-Faring"}})),
        "/avatar/10000089": (200, _detail({**_FURINA_ROW, "fetter": {"title": "Endless Solo of Solitude"}})),
        "/avatar": (200, _avatar_index(_YUKONG_ROW, _FURINA_ROW)),
    }
    client = GenshinCatalogClient(base_url="https://yatta.test/api/v2/en")
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        for query in ("юко", "Юко", "Yuko", "Аналіз юко"):
            assert await client.search(query) is None
        yukong = await client.search("Yukong")
        furina = await client.search("Furina")
    assert yukong is not None and yukong.name == "Yukong"
    assert furina is not None and furina.name == "Furina"


@pytest.mark.asyncio
async def test_genshin_search_inflected_dehya_apostrophe() -> None:
    _ScriptedSession.responses = {
        "/avatar/10000079": (200, _detail({**_DEHYA_ROW, "fetter": {"title": "Flame-Mane"}})),
        "/avatar": (200, _avatar_index(_DEHYA_ROW)),
    }
    client = GenshinCatalogClient(base_url="https://yatta.test/api/v2/en")
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        for query in ("Дех'я", "Дех'ї", "Дех'ю"):
            hit = await client.search(query)
            assert hit is not None and hit.name == "Dehya"


@pytest.mark.asyncio
async def test_genshin_honest_miss_does_not_invent_hit() -> None:
    _ScriptedSession.responses = {
        "/avatar": (200, _avatar_index(_ALBEDO_ROW)),
    }
    client = GenshinCatalogClient(base_url="https://yatta.test/api/v2/en")
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        assert await client.search("Nobody") is None


@pytest.mark.asyncio
async def test_genshin_falls_back_to_icon_when_splash_missing() -> None:
    manekin = {
        "id": 10000117,
        "name": "Manekin",
        "element": "Fire",
        "weaponType": "WEAPON_SWORD_ONE_HAND",
        "region": "NATLAN",
        "rank": 5,
        "icon": "UI_AvatarIcon_MannequinBoy",
    }
    _ScriptedSession.responses = {
            "/avatar/10000117": (200, _detail(manekin)),
        "/avatar": (200, _avatar_index(manekin)),
    }
    _ScriptedSession.heads = {
        "UI_Gacha_AvatarImg_MannequinBoy.png": (404, {}),
        "UI_AvatarIcon_MannequinBoy.png": (200, {"Content-Type": "image/png", "Content-Length": "800"}),
    }
    client = GenshinCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/assets/UI",
    )
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        entry = await client.search("Manekin")
    assert entry is not None
    assert entry.image_url == "https://yatta.test/assets/UI/UI_AvatarIcon_MannequinBoy.png"


@pytest.mark.asyncio
async def test_genshin_search_character_and_weapon() -> None:
    _ScriptedSession.responses = {
            "/weapon/11502": (
                200,
                _detail(
                    {
                        "id": 11502,
                        "name": "Skyward Blade",
                        "type": "WEAPON_SWORD_ONE_HAND",
                        "rank": 5,
                        "icon": "UI_EquipIcon_Sword_Dvalin",
                        "description": "The sword of a knight that symbolizes the restored honor of Dvalin.",
                    }
                ),
            ),
            "/avatar/10000038": (
                200,
                _detail({**_ALBEDO_ROW, "fetter": {"title": "Kreideprinz", "detail": "Chief Alchemist."}}),
            ),
        "/weapon": (
            200,
            {
                "response": 200,
                "data": {
                    "items": {
                        "11502": {
                            "id": 11502,
                            "name": "Skyward Blade",
                            "type": "WEAPON_SWORD_ONE_HAND",
                            "rank": 5,
                            "icon": "UI_EquipIcon_Sword_Dvalin",
                        }
                    }
                },
            },
        ),
        "/avatar": (200, _avatar_index(_ALBEDO_ROW)),
    }
    client = GenshinCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/assets/UI",
    )
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        character = await client.search("Albedo")
        weapon = await client.search("Skyward Blade", kinds=("weapons",))
    assert character is not None
    assert character.name == "Albedo"
    assert character.attribute("Element") == "Geo"
    assert character.image_url.endswith("/UI_Gacha_AvatarImg_Albedo.png")
    assert weapon is not None
    assert weapon.name == "Skyward Blade"
    assert weapon.kind == "weapon"
    assert weapon.image_url.endswith("/UI_EquipIcon_Sword_Dvalin.png")


@pytest.mark.asyncio
async def test_genshin_entry_cache_avoids_second_network_call() -> None:
    calls: list[str] = []

    class _CountingSession(_ScriptedSession):
        def get(self, url: str, **_kwargs):
            calls.append(url)
            return _ScriptedResponse(url, self.responses)

        def head(self, url: str, allow_redirects: bool = True, **_kwargs):
            calls.append(f"HEAD:{url}")
            return _ScriptedHead(url, self.heads)

    _CountingSession.responses = {
            "/avatar/10000038": (200, _detail({**_ALBEDO_ROW, "fetter": {"title": "Kreideprinz"}})),
    }
    _CountingSession.heads = {}
    client = GenshinCatalogClient(base_url="https://yatta.test/api/v2/en")
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _CountingSession):
        first = await client.get("characters", "10000038")
        second = await client.get("characters", "10000038")
    assert first is not None and second is not None
    assert first.name == second.name == "Albedo"
    assert sum(1 for url in calls if url.endswith("/avatar/10000038")) == 1


@pytest.mark.asyncio
async def test_fallback_empty_providers_raises() -> None:
    with pytest.raises(ValueError):
        FallbackFranchiseCatalog(())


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
