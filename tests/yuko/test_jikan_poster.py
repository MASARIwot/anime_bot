from __future__ import annotations

import asyncio
from datetime import datetime
from unittest.mock import patch

import aiohttp
import pytest
from aiogram.types import Chat, Message, User

from yuko.domain.turn import OutgoingMessage, TurnResult
from yuko.integrations.anime import JikanClient
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.turn import (
    extract_poster_query,
    poster_image_from_hit,
    resolve_poster_title,
    should_send_poster,
    wants_poster_ask,
)
from yuko.telegram.presenters.send import honest_poster_text, send_turn_result


class _SlowSession:
    """Pretend Jikan never answers until the client timeout fires."""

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
        raise aiohttp.ServerTimeoutError("slow jikan")

    async def __aexit__(self, *args):
        return False


@pytest.mark.asyncio
async def test_jikan_fail_fast_does_not_block_for_minutes() -> None:
    client = JikanClient(
        timeout=aiohttp.ClientTimeout(total=0.2, connect=0.1, sock_read=0.1),
        max_attempts=2,
        retry_delay=0.05,
    )
    started = asyncio.get_running_loop().time()
    with patch("yuko.integrations.anime.aiohttp.ClientSession", _SlowSession):
        result = await client.search("Mushishi")
    elapsed = asyncio.get_running_loop().time() - started
    assert result is None
    assert elapsed < 2.0


@pytest.mark.asyncio
async def test_jikan_returns_stale_airing_when_refresh_times_out() -> None:
    client = JikanClient(
        timeout=aiohttp.ClientTimeout(total=0.15, connect=0.1, sock_read=0.1),
        max_attempts=2,
        retry_delay=0.02,
    )
    client._airing = [{"title": "Stale Show", "score": 9, "synopsis": "cached", "image_url": "https://x/y.jpg"}]
    client._fetched_at = datetime(2000, 1, 1)
    with patch("yuko.integrations.anime.aiohttp.ClientSession", _SlowSession):
        shows = await client.currently_airing(limit=3)
    assert shows[0]["title"] == "Stale Show"


@pytest.mark.asyncio
async def test_jikan_search_cache_avoids_second_network_call() -> None:
    client = JikanClient()
    payload = {
        "data": [
            {
                "mal_id": 457,
                "title": "Mushishi",
                "score": 8.7,
                "status": "Finished Airing",
                "synopsis": "A wandering sage.",
                "url": "https://example.test/mushishi",
                "images": {"jpg": {"large_image_url": "https://example.test/mushishi.jpg"}},
                "trailer": {},
            }
        ]
    }

    class _OkSession:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def get(self, url, **_kwargs):
            return _OkResponse(payload)

    class _OkResponse:
        def __init__(self, data) -> None:
            self._data = data
            self.status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def json(self, content_type=None):
            return self._data

    with patch("yuko.integrations.anime.aiohttp.ClientSession", _OkSession):
        first = await client.search("Mushishi")
    assert first is not None
    assert first["image_url"] == "https://example.test/mushishi.jpg"
    with patch("yuko.integrations.anime.aiohttp.ClientSession", _SlowSession):
        second = await client.search("Mushishi")
    assert second == first


def test_should_send_poster_for_explicit_poster_ask() -> None:
    assert should_send_poster("покажи постер Mushishi", None, "Mushishi") is True
    assert wants_poster_ask("скинь фото Frieren") is True
    assert wants_poster_ask("find images of High School DxD") is True
    assert wants_poster_ask("Юко, просто матча") is False
    assert wants_poster_ask("покажи що думаєш") is False
    assert should_send_poster("скинь фото Frieren", None, "Sousou no Frieren") is True
    assert extract_poster_query("скинь постер Frieren") == "Frieren"
    assert extract_poster_query("find images of High School DxD") == "High School DxD"
    assert poster_image_from_hit(
        "Mushishi",
        {"title": "Mushishi", "image_url": "https://example.test/poster.jpg"},
    ) == "https://example.test/poster.jpg"


def test_resolve_poster_title_uses_hit_when_model_omits_anime_image() -> None:
    hit = {
        "title": "Sousou no Frieren",
        "image_url": "https://example.test/frieren.jpg",
    }
    assert (
        resolve_poster_title(
            "скинь фото Frieren",
            anime_image=None,
            anime_context=None,
            anime_hit=hit,
        )
        == "Sousou no Frieren"
    )
    assert (
        resolve_poster_title(
            "просто балакаємо",
            anime_image=None,
            anime_context=None,
            anime_hit=hit,
        )
        is None
    )
    assert (
        resolve_poster_title(
            "постер DxD",
            anime_image="High School DxD",
            anime_context=None,
            anime_hit=None,
        )
        == "High School DxD"
    )


def test_honest_poster_text_strips_false_claim() -> None:
    text = 'Ось постер "My Neighbor Totoro":\nГарний фільм.'
    fixed = honest_poster_text(text, language="uk")
    assert "Ось постер" not in fixed
    assert "Не вдалося підтягнути постер зараз." in fixed
    en = honest_poster_text("Here's the poster for Mushishi!\nNice show.", language="en")
    assert "Here's the poster" not in en
    assert "couldn't fetch the poster" in en.lower()


def _message(**overrides) -> Message:
    payload = dict(
        message_id=10,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=7, type="private", first_name="Оля"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        text="постер",
    )
    payload.update(overrides)
    return Message(**payload)


class _Sink:
    def __init__(self, inner: Message) -> None:
        self._inner = inner
        self.photos: list[str] = []
        self.captions: list[str] = []
        self.replies: list[str] = []
        self.chat = inner.chat

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    async def answer_photo(self, photo, caption=None, **kwargs):
        self.photos.append(photo)
        self.captions.append(caption or "")
        return _message(message_id=88, text=caption or "")

    async def reply(self, text: str, **kwargs):
        self.replies.append(text)
        return _message(message_id=77, text=text)


class _Bot:
    async def send_chat_action(self, chat_id, action) -> None:
        return None

    async def send_sticker(self, *args, **kwargs):
        raise AssertionError("sticker not expected")


class _Turns:
    async def record_sent_reply(self, **kwargs) -> None:
        return None


@pytest.mark.asyncio
async def test_send_turn_result_sends_poster_from_url() -> None:
    sink = _Sink(_message())
    result = TurnResult(
        kind="reply",
        messages=(OutgoingMessage(text='Ось постер "Mushishi":'),),
        chat_id=7,
        user_id=7,
        language="uk",
        chat_type="private",
        poster_title="Mushishi",
        poster_url="https://example.test/mushishi.jpg",
    )
    await send_turn_result(
        bot=_Bot(),  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=result,
        catalog=StickerCatalog.load(),
        cooldown=StickerCooldown(),
        turns=_Turns(),  # type: ignore[arg-type]
        poster_lookup=None,
    )
    assert sink.photos == ["https://example.test/mushishi.jpg"]
    assert sink.captions == ["Mushishi"]
    assert sink.replies  # text still goes out


@pytest.mark.asyncio
async def test_send_turn_result_honest_when_poster_missing() -> None:
    sink = _Sink(_message())
    result = TurnResult(
        kind="reply",
        messages=(OutgoingMessage(text='Ось постер "Mushishi":\nСпробуй подивитись.'),),
        chat_id=7,
        user_id=7,
        language="uk",
        chat_type="private",
        poster_title="Mushishi",
    )

    async def missing(_title: str):
        return None

    await send_turn_result(
        bot=_Bot(),  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=result,
        catalog=StickerCatalog.load(),
        cooldown=StickerCooldown(),
        turns=_Turns(),  # type: ignore[arg-type]
        poster_lookup=missing,
    )
    assert sink.photos == []
    assert sink.replies
    assert "Ось постер" not in sink.replies[0]
    assert "Не вдалося підтягнути постер зараз." in sink.replies[0]


@pytest.mark.asyncio
async def test_send_turn_result_lookup_path_sends_photo() -> None:
    sink = _Sink(_message())
    result = TurnResult(
        kind="reply",
        messages=(OutgoingMessage(text="Here's the poster for Totoro."),),
        chat_id=7,
        user_id=7,
        language="en",
        chat_type="private",
        poster_title="My Neighbor Totoro",
    )

    async def lookup(title: str):
        return {
            "title": title,
            "score": 8.2,
            "image_url": "https://example.test/totoro.jpg",
            "trailer_url": None,
        }

    await send_turn_result(
        bot=_Bot(),  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=result,
        catalog=StickerCatalog.load(),
        cooldown=StickerCooldown(),
        turns=_Turns(),  # type: ignore[arg-type]
        poster_lookup=lookup,
    )
    assert sink.photos == ["https://example.test/totoro.jpg"]


@pytest.mark.asyncio
async def test_send_turn_result_uses_ua_poster_caption() -> None:
    sink = _Sink(_message())
    result = TurnResult(
        kind="reply",
        messages=(OutgoingMessage(text="Так, ось Фуріна."),),
        chat_id=7,
        user_id=7,
        language="uk",
        chat_type="private",
        poster_title="Furina",
        poster_caption="Фуріна",
        poster_url="https://example.test/furina.png",
    )
    await send_turn_result(
        bot=_Bot(),  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=result,
        catalog=StickerCatalog.load(),
        cooldown=StickerCooldown(),
        turns=_Turns(),  # type: ignore[arg-type]
        poster_lookup=None,
    )
    assert sink.photos == ["https://example.test/furina.png"]
    assert sink.captions == ["Фуріна"]
