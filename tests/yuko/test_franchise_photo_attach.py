"""Genshin / franchise photo asks must attach catalog media like anime posters."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from tests.yuko.fakes import FakeAnime, FakeGenshinCatalog, FakeIntent, FakeReply, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.domain.franchise import CatalogEntry
from yuko.domain.turn import ReplyDraft
from yuko.integrations.franchise import CatalogRegistry, format_entry_context
from yuko.integrations.gsi_fly import GsiFlyClient, _first_image_url, _youtube_thumbnail
from yuko.services.turn import extract_poster_query, resolve_franchise_poster, wants_poster_ask


def test_ua_albedo_photo_ask_extracts_clean_query() -> None:
    assert wants_poster_ask("Є фото Альбедо?")
    assert extract_poster_query("Є фото Альбедо?") == "Альбедо"
    assert extract_poster_query("Юко, закинь фото Альбедо сюди") == "Альбедо"


def test_youtube_media_url_becomes_telegram_thumb() -> None:
    assert (
        _youtube_thumbnail("https://youtu.be/dzpmNU8WJVg")
        == "https://img.youtube.com/vi/dzpmNU8WJVg/hqdefault.jpg"
    )
    assert (
        _youtube_thumbnail("https://www.youtube.com/watch?v=EgnqSKptayI")
        == "https://img.youtube.com/vi/EgnqSKptayI/hqdefault.jpg"
    )
    assert _first_image_url(
        {"artwork": ["https://genshin-impact.fandom.com/wiki/Albedo"], "videos": ["https://youtu.be/dzpmNU8WJVg"]}
    ) == "https://img.youtube.com/vi/dzpmNU8WJVg/hqdefault.jpg"
    # Direct stills still win over video thumbs.
    assert (
        _first_image_url(
            {
                "artwork": ["https://cdn.example.test/albedo.png"],
                "videos": ["https://youtu.be/dzpmNU8WJVg"],
            }
        )
        == "https://cdn.example.test/albedo.png"
    )


def test_resolve_franchise_poster_only_on_photo_ask() -> None:
    entry = CatalogEntry(
        franchise_id="genshin",
        kind="character",
        entity_id="29",
        name="Albedo",
        summary="Kreideprinz",
        image_url="https://img.youtube.com/vi/dzpmNU8WJVg/hqdefault.jpg",
    )
    title, url = resolve_franchise_poster("Є фото Альбедо?", entry)
    assert title == "Albedo"
    assert url == entry.image_url
    assert resolve_franchise_poster("розкажи про Альбедо", entry) == (None, None)


def test_format_entry_context_mentions_attachable_image() -> None:
    entry = CatalogEntry(
        franchise_id="genshin",
        kind="character",
        entity_id="29",
        name="Albedo",
        summary="Kreideprinz",
        image_url="https://cdn.example.test/albedo.png",
        source_url="https://genshin-impact.fandom.com/wiki/Albedo",
    )
    block = format_entry_context(entry, source_label="Genshin Impact (character)")
    assert "cdn.example.test/albedo.png" in block
    assert "cannot send images" in block.lower() or "Telegram will attach" in block


@pytest.mark.asyncio
async def test_gsi_fly_uses_youtube_thumb_when_media_has_no_direct_image() -> None:
    class _ScriptedSession:
        responses = {
            "/characters/search?name=Albedo": (
                200,
                {
                    "page": 1,
                    "results": [{"id": 29, "name": "Albedo", "vision": "Geo", "weapon": "Sword"}],
                    "total_results": 1,
                },
            ),
            "/characters/29/media": (
                200,
                {
                    "result": {
                        "videos": ["https://youtu.be/dzpmNU8WJVg"],
                        "artwork": ["https://genshin-impact.fandom.com/wiki/Albedo"],
                        "character": {"id": 29, "name": "Albedo"},
                    }
                },
            ),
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
                        "wiki_url": "https://genshin-impact.fandom.com/wiki/Albedo",
                    }
                },
            ),
        }

        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def get(self, url: str):
            return _ScriptedResponse(url, self.responses)

    class _ScriptedResponse:
        def __init__(self, url: str, responses: dict) -> None:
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
            return {}

    client = GsiFlyClient(base_url="https://gsi.test")
    with patch("yuko.integrations.gsi_fly.aiohttp.ClientSession", _ScriptedSession):
        entry = await client.search("Albedo")
    assert entry is not None
    assert entry.image_url == "https://img.youtube.com/vi/dzpmNU8WJVg/hqdefault.jpg"


@pytest.mark.asyncio
async def test_ua_albedo_photo_ask_attaches_franchise_image(sessions) -> None:
    """Live miss after #26: «Є фото Альбедо?» only dumped Fandom links."""
    catalog = FakeGenshinCatalog(
        CatalogEntry(
            franchise_id="genshin",
            kind="character",
            entity_id="29",
            name="Albedo",
            summary="Chief Alchemist.",
            image_url="https://example.test/albedo.png",
            source_url="https://genshin-impact.fandom.com/wiki/Albedo",
            attributes={"Element": "Geo", "Weapon": "Sword"},
        )
    )
    anime = FakeAnime(hits={})
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(
            ReplyDraft(
                text="Ось Альбедо — гео алхімік. Можу лише кинути посилання на вікі.",
                anime_image=None,
                language="uk",
            )
        ),
        catalogs=CatalogRegistry((catalog,)),
        anime=anime,
        web=FakeWeb(),
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Є фото Альбедо?")
    )
    assert result.kind == "reply"
    assert catalog.calls  # franchise lookup ran
    assert anime.search_calls == []  # franchise hit stops the chain
    assert result.poster_title == "Albedo"
    assert result.poster_url == "https://example.test/albedo.png"
    assert "Image:" in (reply.last_user_text or "")
    assert "Telegram will attach" in (reply.last_user_text or "")


@pytest.mark.asyncio
async def test_genshin_keyword_photo_ask_stays_on_game_search(sessions) -> None:
    catalog = FakeGenshinCatalog()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Ось Альбедо.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        anime=FakeAnime(hits={}),
        web=FakeWeb(),
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Yuko send Albedo photo from genshin")
    )
    assert result.poster_title == "Albedo"
    assert result.poster_url == "https://example.test/albedo.png"
    assert "Albedo" in (reply.last_user_text or "")
