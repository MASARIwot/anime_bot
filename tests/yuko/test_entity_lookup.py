"""Ambiguous-name chain: franchise → anime → web. UA-first fixtures."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeAnime, FakeGenshinCatalog, FakeIntent, FakeReply, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.domain.franchise import CatalogEntry
from yuko.domain.turn import ReplyDraft
from yuko.integrations.franchise import CatalogRegistry
from yuko.repositories.users import PostgresUserRepository
from yuko.services.entity_lookup import (
    EntityLookupChain,
    ENTITY_ASK_HINTS,
    extract_entity_query,
    looks_like_entity_ask,
)


def test_ua_entity_ask_cues() -> None:
    assert looks_like_entity_ask("Юко, розкажи про Альбедо")
    assert looks_like_entity_ask("хто така Райден?")
    assert looks_like_entity_ask("що таке DDR5?")
    assert looks_like_entity_ask("tell me about Frieren")
    assert not looks_like_entity_ask("просто матча в кафе")
    assert "розкажи про" in ENTITY_ASK_HINTS
    assert "хто такий" in ENTITY_ASK_HINTS


def test_extract_entity_query_ua_and_en() -> None:
    assert extract_entity_query("Юко, розкажи про Альбедо") == "альбедо"
    assert extract_entity_query("хто такий Hu Tao?") == "hu tao"
    assert extract_entity_query("tell me about Frieren") == "frieren"
    assert extract_entity_query("що таке DDR5?") == "ddr5"
    assert extract_entity_query("Юко?") is None


@pytest.mark.asyncio
async def test_chain_stops_on_franchise_hit() -> None:
    catalog = FakeGenshinCatalog()
    anime = FakeAnime()
    web = FakeWeb()
    chain = EntityLookupChain(catalogs=CatalogRegistry((catalog,)), anime=anime, web=web)
    hit = await chain.resolve("Albedo", text_hint="розкажи про Альбедо", today="December 2026")
    assert hit is not None
    assert hit.source == "franchise"
    assert hit.franchise_entry is not None
    assert hit.franchise_entry.name == "Albedo"
    assert anime.search_calls == []
    assert web.context_calls == []


@pytest.mark.asyncio
async def test_chain_falls_through_to_anime() -> None:
    catalog = FakeGenshinCatalog(miss=True)
    anime = FakeAnime(
        hits={
            "Attack on Titan": {
                "mal_id": 16498,
                "title": "Shingeki no Kyojin",
                "score": 9,
                "status": "Finished",
                "synopsis": "Titans.",
                "url": "https://example.test/aot",
                "image_url": None,
                "trailer_url": None,
                "source": "fake",
            }
        }
    )
    web = FakeWeb()
    chain = EntityLookupChain(catalogs=CatalogRegistry((catalog,)), anime=anime, web=web)
    hit = await chain.resolve("Attack on Titan", text_hint="розкажи про Атаку Титанів")
    assert hit is not None
    assert hit.source == "anime"
    assert hit.anime_hit is not None
    assert "Shingeki" in hit.context
    assert catalog.calls == ["Attack on Titan"]
    assert web.context_calls == []


@pytest.mark.asyncio
async def test_chain_falls_through_to_web() -> None:
    catalog = FakeGenshinCatalog(miss=True)
    anime = FakeAnime(miss=True)
    web = FakeWeb()
    chain = EntityLookupChain(catalogs=CatalogRegistry((catalog,)), anime=anime, web=web)
    hit = await chain.resolve("DDR5", text_hint="що таке DDR5?")
    assert hit is not None
    assert hit.source == "web"
    assert "Live web results" in hit.context
    assert anime.search_calls == ["DDR5"]
    assert web.context_calls == ["DDR5"]


@pytest.mark.asyncio
async def test_chain_honest_total_miss() -> None:
    chain = EntityLookupChain(
        catalogs=CatalogRegistry((FakeGenshinCatalog(miss=True),)),
        anime=FakeAnime(miss=True),
        web=FakeWeb(miss=True),
    )
    assert await chain.resolve("NobodyKnown") is None


@pytest.mark.asyncio
async def test_turn_ua_entity_lookup_prefers_franchise(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog()
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="entity_lookup", query="Albedo", ambiguous=True),
        reply=FakeReply(ReplyDraft(text="Альбедо — гео алхімік з Мондштадта.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, розкажи про Альбедо")
    )
    assert result.kind == "reply"
    assert catalog.calls == ["Albedo"]
    assert anime.search_calls == []
    assert web.context_calls == []
    assert "Albedo" in reply.last_user_text
    assert "Genshin Impact" in reply.last_user_text


@pytest.mark.asyncio
async def test_turn_ua_entity_lookup_falls_to_anime(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog(miss=True)
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="entity_lookup", query="Mushishi"),
        reply=FakeReply(ReplyDraft(text="Мушіші — спокійне аніме.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, розкажи про Mushishi")
    )
    assert result.kind == "reply"
    assert catalog.calls == ["Mushishi"]
    assert anime.search_calls == ["Mushishi"]
    assert web.context_calls == []
    assert "Live anime data" in reply.last_user_text
    assert "Mushishi" in reply.last_user_text


@pytest.mark.asyncio
async def test_turn_ua_entity_lookup_falls_to_web(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog(miss=True)
    anime = FakeAnime(miss=True)
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="entity_lookup", query="DDR5"),
        reply=FakeReply(ReplyDraft(text="DDR5 — покоління памʼяті.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, що таке DDR5?")
    )
    assert result.kind == "reply"
    assert catalog.calls == ["DDR5"]
    assert anime.search_calls == ["DDR5"]
    assert web.context_calls == ["DDR5"]
    assert "Live web results" in reply.last_user_text


@pytest.mark.asyncio
async def test_keyword_fallback_routes_ua_ask_to_entity_lookup(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog(
        CatalogEntry(
            franchise_id="genshin",
            kind="character",
            entity_id="raiden",
            name="Raiden Shogun",
            summary="Electro Archon.",
            attributes={"Element": "Electro"},
        )
    )
    anime = FakeAnime(miss=True)
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Райден — електро архонт.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, розкажи про Raiden")
    )
    assert result.kind == "reply"
    assert catalog.calls  # franchise tried first
    assert "Raiden" in reply.last_user_text
    assert anime.search_calls == []  # solid franchise hit stops the chain
    assert web.context_calls == []


@pytest.mark.asyncio
async def test_ambiguous_anime_intent_promotes_to_chain(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog(miss=True)
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="anime_search", query="Frieren", ambiguous=True),
        reply=FakeReply(ReplyDraft(text="Фрірен — ельфійка.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, розкажи про Frieren")
    )
    assert result.kind == "reply"
    assert catalog.calls == ["Frieren"]
    assert anime.search_calls == ["Frieren"]
    assert "Live anime data" in reply.last_user_text


@pytest.mark.asyncio
async def test_clear_genshin_ask_stays_on_game_search(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    catalog = FakeGenshinCatalog()
    anime = FakeAnime()
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Так, Альбедо.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Yuko tell me about Albedo in genshin")
    )
    assert result.kind == "reply"
    assert catalog.calls
    assert anime.search_calls == []  # dedicated game_search, not the full chain past franchise
    assert web.context_calls == []
    assert "Albedo" in reply.last_user_text
