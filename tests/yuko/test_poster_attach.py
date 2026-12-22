"""Poster/photo asks must attach AniList/Jikan media, not shopping-link replies."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeAnime, FakeIntent, FakeReply, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import ReplyDraft
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.persona import PersonaBuilder
from yuko.services.stickers import StickerCatalog


@pytest.mark.asyncio
async def test_web_search_poster_ask_reroutes_to_anime_and_attaches(sessions) -> None:
    """Live failure mode: 'find images / скинь фото' became web → Pinterest/Etsy links."""
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime(
        hits={
            "Frieren": {
                "mal_id": 52991,
                "title": "Sousou no Frieren",
                "score": 9.0,
                "status": "Finished",
                "synopsis": "An elf mage.",
                "url": "https://example.test/frieren",
                "image_url": "https://example.test/frieren.jpg",
                "trailer_url": None,
                "source": "anilist",
            }
        }
    )
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query="Frieren poster pinterest"),
        reply=FakeReply(
            ReplyDraft(
                text="Ось офіційний постер Frieren.",
                anime_image=None,  # model forgot — hit must still drive the photo
                language="uk",
            )
        ),
        anime=anime,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, скинь фото Frieren")
    )
    assert result.kind == "reply"
    assert anime.search_calls == ["Frieren"]
    assert web.context_calls == []
    assert result.poster_title == "Sousou no Frieren"
    assert result.poster_url == "https://example.test/frieren.jpg"
    assert "Official poster" in reply.last_user_text
    assert "Pinterest" in reply.last_user_text


@pytest.mark.asyncio
async def test_dxd_poster_ask_attaches_official_image(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    anime = FakeAnime(
        hits={
            "High School DxD": {
                "mal_id": 18507,
                "title": "High School DxD",
                "score": 7.3,
                "status": "Finished",
                "synopsis": "Occult club chaos.",
                "url": "https://example.test/dxd",
                "image_url": "https://example.test/dxd.jpg",
                "trailer_url": None,
                "source": "anilist",
            }
        }
    )
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(
            ReplyDraft(
                text="Офіційний постер High School DxD — без зайвого NSFW.",
                anime_image="High School DxD",
                language="uk",
            )
        ),
        anime=anime,
        web=FakeWeb(),
    )
    # WEB_FALLBACK "find" would otherwise force web_search.
    result = await turns.handle(
        turn(
            chat_type="supergroup",
            chat_id=-100,
            text="Юко find images of High School DxD poster",
        )
    )
    assert result.kind == "reply"
    assert anime.search_calls
    assert result.poster_title == "High School DxD"
    assert result.poster_url == "https://example.test/dxd.jpg"


@pytest.mark.asyncio
async def test_persona_allows_mild_fanservice_and_poster_attach(sessions) -> None:
    stickers = StickerCatalog.load()
    builder = PersonaBuilder(
        PostgresPromptRuleRepository(sessions),
        PostgresMenuRepository(sessions),
        stickers,
    )
    group = await builder.build(
        chat_type="supergroup",
        language="uk",
        vibe="chill",
        context="(none)",
    )
    assert "PG-17" in group
    assert "fanservice" in group.lower() or "Fanservice" in group
    assert "porn" in group.lower()
    assert "light and funny" in group.lower()
    assert "flirty" in group.lower()
    assert "spam" in group.lower() and "abuse" in group.lower()
    assert "anime_image" in group
    assert "Pinterest" in group or "Etsy" in group
    dm = await builder.build(
        chat_type="private",
        language="uk",
        vibe=None,
        context="(none)",
    )
    assert "official promo art" in dm.lower() or "promo art" in dm.lower()
    assert "flirty" in dm.lower() or "funny" in dm.lower()
