"""Genshin / franchise photo asks must attach catalog media like anime posters."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from tests.yuko.fakes import FakeAnime, FakeGenshinCatalog, FakeIntent, FakeReply, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.domain.franchise import CatalogEntry
from yuko.domain.turn import ReplyDraft
from yuko.integrations.catalog_names import default_cafe_display_names, default_genshin_name_resolver
from yuko.integrations.franchise import CatalogRegistry, format_entry_context
from yuko.integrations.genshin import GenshinCatalogClient, splash_url_for_icon
from yuko.services.turn import extract_poster_query, resolve_franchise_poster, wants_poster_ask


def test_ua_albedo_photo_ask_extracts_clean_query() -> None:
    assert wants_poster_ask("Є фото Альбедо?")
    assert extract_poster_query("Є фото Альбедо?") == "Альбедо"
    assert extract_poster_query("Юко, закинь фото Альбедо сюди") == "Альбедо"


def test_ua_furina_genitive_photo_ask_extracts_query() -> None:
    assert wants_poster_ask("Є фото Фуріни?")
    assert extract_poster_query("Є фото Фуріни?") == "Фуріни"
    assert extract_poster_query("Юко, Є фото Фуріни?") == "Фуріни"


def test_character_splash_url_from_catalog_icon() -> None:
    assert (
        splash_url_for_icon("UI_AvatarIcon_Albedo", asset_base="https://cdn.example.test/UI")
        == "https://cdn.example.test/UI/UI_Gacha_AvatarImg_Albedo.png"
    )


def test_resolve_franchise_poster_only_on_photo_ask() -> None:
    entry = CatalogEntry(
        franchise_id="genshin",
        kind="character",
        entity_id="29",
        name="Albedo",
        summary="Kreideprinz",
        image_url="https://cdn.example.test/UI_Gacha_AvatarImg_Albedo.png",
    )
    title, url = resolve_franchise_poster("Є фото Альбедо?", entry)
    assert title == "Albedo"
    assert url == entry.image_url
    assert resolve_franchise_poster("розкажи про Альбедо", entry) == (None, None)
    assert default_cafe_display_names().caption_name(title, language="uk", source="genshin") == "Альбедо"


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
async def test_genshin_catalog_attaches_character_splash() -> None:
    albedo = {
        "id": 10000038,
        "name": "Albedo",
        "element": "Rock",
        "weaponType": "WEAPON_SWORD_ONE_HAND",
        "region": "MONDSTADT",
        "rank": 5,
        "icon": "UI_AvatarIcon_Albedo",
    }

    class _ScriptedSession:
        responses = {
            "/avatar/10000038": (
                200,
                {"response": 200, "data": {**albedo, "fetter": {"title": "Kreideprinz"}}},
            ),
            "/avatar": (200, {"response": 200, "data": {"items": {"10000038": albedo}}}),
        }

        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def get(self, url: str, **_kwargs):
            return _ScriptedResponse(url, self.responses)

        def head(self, url: str, allow_redirects: bool = True, **_kwargs):
            return _ScriptedHead(url)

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

    class _ScriptedHead:
        def __init__(self, url: str) -> None:
            self._url = url

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        @property
        def status(self) -> int:
            return 200 if self._url.endswith(".png") else 404

        @property
        def headers(self) -> dict[str, str]:
            return {"Content-Type": "image/png", "Content-Length": "1200"}

    client = GenshinCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/assets/UI",
    )
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        entry = await client.search("Albedo")
    assert entry is not None
    assert entry.image_url == "https://yatta.test/assets/UI/UI_Gacha_AvatarImg_Albedo.png"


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
    assert result.poster_caption == "Альбедо"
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
    assert result.poster_caption == "Albedo"
    assert result.poster_url == "https://example.test/albedo.png"
    assert "Albedo" in (reply.last_user_text or "")


class _FurinaResolverCatalog(FakeGenshinCatalog):
    """Catalog fake that resolves UA names the same way GenshinCatalogClient does."""

    def __init__(self) -> None:
        super().__init__(
            CatalogEntry(
                franchise_id="genshin",
                kind="character",
                entity_id="10000089",
                name="Furina",
                summary="Focus of the stage of judgment.",
                image_url="https://example.test/furina.png",
                source_url="https://gi.yatta.moe/en/archive/avatar/10000089/Furina",
                attributes={"Element": "Hydro", "Weapon": "Sword"},
            )
        )
        self._resolver = default_genshin_name_resolver()

    async def search(self, query: str, *, kinds=None):
        self.calls.append(query)
        latin = self._resolver.latin_query(query).strip().lower()
        if latin == "furina":
            return self.entry
        return None


@pytest.mark.asyncio
async def test_ua_furina_genitive_photo_ask_attaches_franchise_image(sessions) -> None:
    """Live MB-60 miss: «Є фото Фуріни?» kept the genitive and skipped catalog art."""
    catalog = _FurinaResolverCatalog()
    anime = FakeAnime(hits={})
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(
            ReplyDraft(
                text="Так, ось Фуріна з Genshin Impact — гідро-зірка Фонтейну.",
                anime_image=None,
                language="uk",
            )
        ),
        catalogs=CatalogRegistry((catalog,)),
        anime=anime,
        web=FakeWeb(),
    )
    result = await turns.handle(
        turn(chat_type="group", chat_id=-5530821534, text="Юко, Є фото Фуріни?")
    )
    assert result.kind == "reply"
    assert catalog.calls
    assert catalog.calls[0] == "Фуріни"
    assert anime.search_calls == []
    assert result.poster_title == "Furina"
    assert result.poster_caption == "Фуріна"
    assert result.poster_url == "https://example.test/furina.png"
    assert "Image:" in (reply.last_user_text or "")
    assert "Telegram will attach" in (reply.last_user_text or "")
