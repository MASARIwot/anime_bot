"""Steam store game lookup: search, facts, header image, honest miss. UA-first."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import aiohttp
import pytest

from tests.yuko.fakes import FakeAnime, FakeGenshinCatalog, FakeIntent, FakeReply, FakeSteam, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.domain.franchise import CatalogEntry
from yuko.domain.steam import SteamGame
from yuko.domain.turn import ReplyDraft
from yuko.integrations.catalog_names import default_steam_name_resolver
from yuko.integrations.franchise import CatalogRegistry
from yuko.integrations.steam import (
    SteamStoreClient,
    extract_steam_query,
    looks_like_steam_ask,
    name_match_score,
    pick_store_item,
    ua_store_price,
)
from yuko.repositories.users import PostgresUserRepository
from yuko.services.entity_lookup import EntityLookupChain
from yuko.services.turn import resolve_steam_poster


class _SlowSession:
    def __init__(self, *args, **kwargs) -> None:
        self.timeout = kwargs.get("timeout") or aiohttp.ClientTimeout()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url, **_kwargs):
        return _SlowResponse(self.timeout)


class _SlowResponse:
    def __init__(self, timeout: aiohttp.ClientTimeout) -> None:
        self._timeout = timeout

    async def __aenter__(self):
        delay = float(self._timeout.total or 30)
        await asyncio.sleep(delay + 0.05)
        raise aiohttp.ServerTimeoutError("slow steam")

    async def __aexit__(self, *args):
        return False


class _ScriptedSession:
    responses: dict[str, tuple[int, object]] = {}

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url: str, **_kwargs):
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


_HADES_SEARCH = {
    "total": 3,
    "items": [
        {
            "id": 1145350,
            "name": "Hades II",
            "type": "app",
            "platforms": {"windows": True, "mac": True, "linux": False},
        },
        {
            "id": 1145360,
            "name": "Hades",
            "type": "app",
            "platforms": {"windows": True, "mac": True, "linux": False},
        },
        {
            "id": 1206340,
            "name": "Hades Original Soundtrack",
            "type": "app",
        },
    ],
}

_HADES_DETAILS = {
    "1145360": {
        "success": True,
        "data": {
            "type": "game",
            "name": "Hades",
            "short_description": "Defy the god of the dead as you hack and slash out of the Underworld.",
            "header_image": "https://cdn.example.test/steam/apps/1145360/header.jpg",
            "capsule_image": "https://cdn.example.test/steam/apps/1145360/capsule.jpg",
            "platforms": {"windows": True, "mac": True, "linux": False},
            "is_free": False,
            "price_overview": {
                "currency": "UAH",
                "final_formatted": "128₴",
                "initial_formatted": "515₴",
                "discount_percent": 75,
            },
        },
    }
}

_WITCHER_SEARCH_UA = {
    "total": 2,
    "items": [
        {"id": 292030, "name": "Відьмак 3: Дикий гін — Перевидання", "type": "app"},
        {"id": 5006530, "name": "Відьмак 3: Дикий гін — Давня пісня", "type": "app"},
    ],
}

_WITCHER_DETAILS = {
    "292030": {
        "success": True,
        "data": {
            "type": "game",
            "name": "Відьмак 3: Дикий гін — Перевидання",
            "short_description": "Відьмак Ґеральт шукання Цірі.",
            "header_image": "https://cdn.example.test/steam/apps/292030/header_ukrainian.jpg",
            "platforms": {"windows": True, "mac": False, "linux": False},
            "is_free": False,
            "price_overview": {"final_formatted": "539₴", "discount_percent": 0},
        },
    }
}

_ELDEN_SEARCH = {
    "total": 2,
    "items": [
        {"id": 1245620, "name": "ELDEN RING", "type": "app"},
        {"id": 2622380, "name": "ELDEN RING NIGHTREIGN", "type": "app"},
    ],
}

_ELDEN_DETAILS = {
    "1245620": {
        "success": True,
        "data": {
            "type": "game",
            "name": "ELDEN RING",
            "short_description": "A new fantasy action RPG.",
            "header_image": "https://cdn.example.test/steam/apps/1245620/header.jpg",
            "platforms": {"windows": True, "mac": False, "linux": False},
            "price_overview": {"final_formatted": "1 169₴"},
        },
    }
}

_TF2_SEARCH = {
    "total": 1,
    "items": [{"id": 440, "name": "Team Fortress 2", "type": "app"}],
}

_TF2_DETAILS = {
    "440": {
        "success": True,
        "data": {
            "type": "game",
            "name": "Team Fortress 2",
            "short_description": "Nine distinct classes.",
            "header_image": "https://cdn.example.test/steam/apps/440/header.jpg",
            "platforms": {"windows": True, "mac": False, "linux": True},
            "is_free": True,
        },
    }
}

_EMPTY_SEARCH = {"total": 0, "items": []}


def test_steam_ask_cues_and_query_extract_ua() -> None:
    assert looks_like_steam_ask("Юко, розкажи про Hades у стімі")
    assert looks_like_steam_ask("скільки коштує Elden Ring в Steam?")
    assert looks_like_steam_ask("що за гра Відьмак 3?")
    assert not looks_like_steam_ask("просто матча в кафе")
    assert extract_steam_query("Юко, розкажи про Hades у стімі") == "Hades"
    assert extract_steam_query("скільки коштує Elden Ring в Steam?") == "Elden Ring"
    assert extract_steam_query("що за гра Відьмак 3?") == "Відьмак 3"


def test_ua_aliases_and_transliteration() -> None:
    resolver = default_steam_name_resolver()
    assert resolver.latin_query("Елден Рінг") == "Elden Ring"
    assert "Elden Ring" in resolver.candidates("Елден Рінг")
    assert resolver.alias("Кіберпанк") == "Cyberpunk 2077"
    assert resolver.alias("Відьмак 3") == "The Witcher 3"
    assert "Dota 2" in resolver.candidates("Дота 2")


def test_hades_does_not_match_sequel_or_soundtrack() -> None:
    assert name_match_score("Hades", "Hades") == 100
    assert name_match_score("Hades", "Hades II") == 0
    picked = pick_store_item("Hades", _HADES_SEARCH["items"])
    assert picked is not None
    assert picked["id"] == 1145360


def test_albedo_character_name_is_not_a_steam_hit() -> None:
    items = [
        {"id": 277520, "name": "Albedo: Eyes from Outer Space", "type": "app"},
        {"id": 364170, "name": "Albedo: Original Soundtrack", "type": "app"},
    ]
    assert pick_store_item("Albedo", items) is None


def test_witcher_subtitle_prefix_picks_base_game() -> None:
    picked = pick_store_item("Відьмак 3", _WITCHER_SEARCH_UA["items"])
    assert picked is not None
    assert picked["id"] == 292030
    english_hits = [
        {"id": 292030, "name": "The Witcher 3: Wild Hunt — Remastered", "type": "app"},
        {"id": 2684660, "name": "The Witcher 3 REDkit", "type": "app"},
        {"id": 5006530, "name": "The Witcher 3: Wild Hunt — Songs of the Past", "type": "app"},
    ]
    picked_en = pick_store_item("The Witcher 3", english_hits)
    assert picked_en is not None
    assert picked_en["id"] == 292030
    assert name_match_score("The Witcher 3", "The Witcher 3 REDkit") == 0


def test_resolve_steam_poster_uses_header() -> None:
    game = SteamGame(
        app_id=1145360,
        name="Hades",
        price="128₴",
        platforms=("Windows",),
        summary="Underworld.",
        image_url="https://cdn.example.test/hades-header.jpg",
    )
    title, url = resolve_steam_poster(game)
    assert title == "Hades"
    assert url == game.image_url
    assert resolve_steam_poster(None) == (None, None)


def test_ua_store_price_writes_grn() -> None:
    assert ua_store_price("128₴") == "128 грн"
    assert ua_store_price("1 169₴") == "1 169 грн"
    assert ua_store_price("128₴ (−75%, було 515₴)") == "128 грн (−75%, було 515 грн)"
    assert ua_store_price("539 UAH") == "539 грн"


@pytest.mark.asyncio
async def test_steam_fail_fast_does_not_block_for_minutes() -> None:
    client = SteamStoreClient(
        timeout=aiohttp.ClientTimeout(total=0.2, connect=0.1, sock_read=0.1),
        max_attempts=2,
        retry_delay=0.05,
    )
    started = asyncio.get_running_loop().time()
    with patch("yuko.integrations.steam.aiohttp.ClientSession", _SlowSession):
        hit = await client.search("Hades", language="uk")
    elapsed = asyncio.get_running_loop().time() - started
    assert hit is None
    assert elapsed < 2.0


@pytest.mark.asyncio
async def test_steam_search_hades_returns_facts_and_header() -> None:
    _ScriptedSession.responses = {
        "storesearch": (200, _HADES_SEARCH),
        "appids=1145360": (200, _HADES_DETAILS),
    }
    client = SteamStoreClient(base_url="https://store.example.test")
    with patch("yuko.integrations.steam.aiohttp.ClientSession", _ScriptedSession):
        game = await client.search("Hades", language="uk")
        english = await client.search("Hades", language="en")
    assert game is not None
    assert game.app_id == 1145360
    assert game.name == "Hades"
    assert game.price == "128 грн (−75%, було 515 грн)"
    assert game.platforms == ("Windows", "Mac")
    assert "Underworld" in game.summary
    assert game.image_url.endswith("header.jpg")
    block = client.format_context(game, as_of="December 2026", language="uk")
    assert "Живі дані Steam" in block
    assert "Ціна:" in block
    assert "128 грн" in block
    assert "UAH" not in block
    assert "header.jpg" in block
    assert english is not None
    assert "128₴" in english.price
    assert "UAH" not in english.price


@pytest.mark.asyncio
async def test_steam_search_ua_witcher_title() -> None:
    _ScriptedSession.responses = {
        "storesearch": (200, _WITCHER_SEARCH_UA),
        "appids=292030": (200, _WITCHER_DETAILS),
        "appids=5006530": (
        200,
        {
            "5006530": {
                "success": True,
                "data": {
                    "type": "dlc",
                    "name": "Відьмак 3: Дикий гін — Давня пісня",
                    "short_description": "DLC",
                },
            }
        },
    ),
    }
    client = SteamStoreClient(base_url="https://store.example.test")
    with patch("yuko.integrations.steam.aiohttp.ClientSession", _ScriptedSession):
        game = await client.search("Відьмак 3", language="uk")
    assert game is not None
    assert game.app_id == 292030
    assert "Відьмак 3" in game.name
    assert game.price == "539 грн"


@pytest.mark.asyncio
async def test_steam_search_ua_elden_ring_transliteration() -> None:
    _ScriptedSession.responses = {
        "storesearch": (200, _ELDEN_SEARCH),
        "appids=1245620": (200, _ELDEN_DETAILS),
    }
    client = SteamStoreClient(base_url="https://store.example.test")
    with patch("yuko.integrations.steam.aiohttp.ClientSession", _ScriptedSession):
        game = await client.search("Елден Рінг", language="uk")
    assert game is not None
    assert game.name == "ELDEN RING"
    assert game.app_id == 1245620
    assert game.price == "1 169 грн"


@pytest.mark.asyncio
async def test_steam_free_game_price_is_honest() -> None:
    _ScriptedSession.responses = {
        "storesearch": (200, _TF2_SEARCH),
        "appids=440": (200, _TF2_DETAILS),
    }
    client = SteamStoreClient(base_url="https://store.example.test")
    with patch("yuko.integrations.steam.aiohttp.ClientSession", _ScriptedSession):
        game = await client.search("Team Fortress 2", language="uk")
    assert game is not None
    assert game.is_free
    assert game.price == "безкоштовно"
    assert "Linux" in game.platforms


@pytest.mark.asyncio
async def test_steam_unknown_name_is_honest_miss() -> None:
    _ScriptedSession.responses = {"storesearch": (200, _EMPTY_SEARCH)}
    client = SteamStoreClient(base_url="https://store.example.test")
    with patch("yuko.integrations.steam.aiohttp.ClientSession", _ScriptedSession):
        game = await client.search("НевідомаГраXYZ123", language="uk")
    assert game is None
    miss = client.miss_context("НевідомаГраXYZ123", language="uk")
    assert "нічого не дав" in miss
    assert "Не вигадуй" in miss


@pytest.mark.asyncio
async def test_steam_details_miss_does_not_invent_facts() -> None:
    _ScriptedSession.responses = {
        "storesearch": (200, _HADES_SEARCH),
        "appdetails": (200, {"1145360": {"success": False}}),
    }
    client = SteamStoreClient(base_url="https://store.example.test")
    with patch("yuko.integrations.steam.aiohttp.ClientSession", _ScriptedSession):
        assert await client.search("Hades", language="uk") is None


@pytest.mark.asyncio
async def test_turn_ua_steam_search_injects_store_facts_and_header(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    steam = FakeSteam()
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="steam_search", query="Hades"),
        reply=FakeReply(ReplyDraft(text="Hades — роглайк про втечу з Аїду.", language="uk")),
        steam=steam,
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, розкажи про Hades у стімі")
    )
    assert result.kind == "reply"
    assert steam.calls == ["Hades"]
    assert "Живі дані Steam" in reply.last_user_text
    assert "128 грн" in reply.last_user_text
    assert result.poster_url == steam.game.image_url
    assert result.poster_title == "Hades"
    assert result.poster_caption == "Hades"
    assert anime.search_calls == []
    assert web.context_calls == []


@pytest.mark.asyncio
async def test_turn_ua_elden_ring_photo_caption_uses_cafe_name(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    elden = SteamGame(
        app_id=1245620,
        name="ELDEN RING",
        price="1 169 грн",
        platforms=("Windows",),
        summary="A new fantasy action RPG.",
        image_url="https://cdn.example.test/steam/apps/1245620/header.jpg",
        source_url="https://store.steampowered.com/app/1245620",
    )
    steam = FakeSteam(elden, hits={"елден рінг": elden, "elden ring": elden})
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="steam_search", query="Елден Рінг"),
        reply=FakeReply(ReplyDraft(text="Елден Рінг зараз у Steam.", language="uk")),
        steam=steam,
        anime=FakeAnime(),
        web=FakeWeb(),
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, розкажи про Елден Рінг у стімі")
    )
    assert result.kind == "reply"
    assert steam.calls
    assert result.poster_title == "ELDEN RING"
    assert result.poster_caption == "Елден Рінг"
    assert result.poster_url == steam.game.image_url
    assert "1 169 грн" in (reply.last_user_text or "")


@pytest.mark.asyncio
async def test_turn_ua_hades_tell_me_about_keeps_steam_price(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog(
        CatalogEntry(
            franchise_id="warhammer40k",
            kind="unit",
            entity_id="hades-drill",
            name="Hades Breaching Drill",
            summary="Astra Militarum siege drill.",
        )
    )
    steam = FakeSteam()
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="entity_lookup", query="Hades"),
        reply=FakeReply(ReplyDraft(text="Hades — роглайк про втечу з Аїду.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        steam=steam,
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="group", chat_id=-5530821534, text="Юко, Розкажи про Hades")
    )
    assert result.kind == "reply"
    assert steam.calls == ["Hades"]
    assert "Живі дані Steam" in reply.last_user_text
    assert "128 грн" in reply.last_user_text
    assert "Hades Breaching Drill" not in reply.last_user_text
    assert result.poster_url == steam.game.image_url
    assert result.poster_title == "Hades"
    assert result.poster_caption == "Hades"
    assert anime.search_calls == []
    assert web.context_calls == []


@pytest.mark.asyncio
async def test_turn_ua_steam_honest_miss(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    steam = FakeSteam(miss=True)
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="steam_search", query="НевідомаГраXYZ123"),
        reply=FakeReply(ReplyDraft(text="Такої гри в Steam не знайшла.", language="uk")),
        steam=steam,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, що за гра НевідомаГраXYZ123 у стімі?")
    )
    assert result.kind == "reply"
    assert steam.calls
    assert "нічого не дав" in reply.last_user_text
    assert result.poster_url is None


@pytest.mark.asyncio
async def test_keyword_fallback_routes_ua_steam_ask(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    steam = FakeSteam()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Hades зараз зі знижкою.", language="uk")),
        steam=steam,
        anime=FakeAnime(miss=True),
        web=FakeWeb(),
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, скільки коштує Hades у стімі?")
    )
    assert result.kind == "reply"
    assert steam.calls
    assert "Живі дані Steam" in reply.last_user_text


@pytest.mark.asyncio
async def test_entity_chain_uses_steam_before_anime() -> None:
    catalog = FakeGenshinCatalog(miss=True)
    steam = FakeSteam()
    anime = FakeAnime()
    web = FakeWeb()
    chain = EntityLookupChain(
        catalogs=CatalogRegistry((catalog,)),
        steam=steam,
        anime=anime,
        web=web,
    )
    hit = await chain.resolve("Hades", text_hint="розкажи про Hades", today="December 2026")
    assert hit is not None
    assert hit.source == "steam"
    assert hit.steam_game is not None
    assert hit.steam_game.name == "Hades"
    assert anime.search_calls == []
    assert web.context_calls == []


@pytest.mark.asyncio
async def test_entity_chain_keeps_franchise_ahead_of_steam() -> None:
    catalog = FakeGenshinCatalog()
    steam = FakeSteam()
    anime = FakeAnime()
    chain = EntityLookupChain(
        catalogs=CatalogRegistry((catalog,)),
        steam=steam,
        anime=anime,
        web=FakeWeb(),
    )
    hit = await chain.resolve("Albedo", text_hint="розкажи про Альбедо")
    assert hit is not None
    assert hit.source == "franchise"
    assert steam.calls == []


@pytest.mark.asyncio
async def test_entity_chain_prefers_exact_steam_over_partial_franchise() -> None:
    catalog = FakeGenshinCatalog(
        CatalogEntry(
            franchise_id="warhammer40k",
            kind="unit",
            entity_id="hades-drill",
            name="Hades Breaching Drill",
            summary="Astra Militarum siege drill.",
        )
    )
    steam = FakeSteam()
    anime = FakeAnime()
    web = FakeWeb()
    chain = EntityLookupChain(
        catalogs=CatalogRegistry((catalog,)),
        steam=steam,
        anime=anime,
        web=web,
    )
    hit = await chain.resolve("Hades", text_hint="Юко, Розкажи про Hades", today="December 2026")
    assert hit is not None
    assert hit.source == "steam"
    assert hit.steam_game is not None
    assert hit.steam_game.name == "Hades"
    assert "128 грн" in hit.context
    assert steam.calls == ["Hades"]
    assert anime.search_calls == []
    assert web.context_calls == []


@pytest.mark.asyncio
async def test_entity_chain_keeps_partial_franchise_when_steam_misses() -> None:
    catalog = FakeGenshinCatalog(
        CatalogEntry(
            franchise_id="warhammer40k",
            kind="unit",
            entity_id="guilliman",
            name="Roboute Guilliman",
            summary="Primarch of the Ultramarines.",
        )
    )
    steam = FakeSteam(miss=True)
    anime = FakeAnime()
    chain = EntityLookupChain(
        catalogs=CatalogRegistry((catalog,)),
        steam=steam,
        anime=anime,
        web=FakeWeb(),
    )
    hit = await chain.resolve("Guilliman", text_hint="Юко, хто такий Guilliman?")
    assert hit is not None
    assert hit.source == "franchise"
    assert hit.franchise_entry is not None
    assert hit.franchise_entry.name == "Roboute Guilliman"
    assert steam.calls == ["Guilliman"]
    assert anime.search_calls == []


@pytest.mark.asyncio
async def test_clear_genshin_ask_does_not_use_steam(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog()
    steam = FakeSteam()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Так, Альбедо.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        steam=steam,
        anime=FakeAnime(),
        web=FakeWeb(),
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Yuko tell me about Albedo in genshin")
    )
    assert result.kind == "reply"
    assert catalog.calls
    assert steam.calls == []
    assert "Albedo" in reply.last_user_text
