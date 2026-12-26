"""Typing cue and vision download start only after Yuko decides to reply."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO

import pytest
from aiogram.types import Chat, Message, PhotoSize, User

from tests.yuko.fakes import FakeAnime
from tests.yuko.helpers import build_turns
from yuko.repositories.users import PostgresUserRepository
from yuko.services.privacy import PrivacyService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.messages import handle_message

CHAT_ID = -100
IDENTITY = BotIdentity(id=99, username="yuko_bot")


def _message(**overrides) -> Message:
    payload = dict(
        message_id=10,
        date=datetime(2026, 12, 22, 21, 0, 0),
        chat=Chat(id=CHAT_ID, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        text="Юко, привіт",
    )
    payload.update(overrides)
    return Message(**payload)


def _photo(**overrides) -> Message:
    payload = dict(
        text=None,
        caption=None,
        photo=[PhotoSize(file_id="large", file_unique_id="l", width=80, height=80, file_size=12)],
    )
    payload.update(overrides)
    return _message(**payload)


class RecordingBot:
    def __init__(self) -> None:
        self.actions: list[str] = []
        self.drafts: list[int] = []
        self.downloads: list[str] = []

    async def send_chat_action(self, chat_id, action, **kwargs) -> None:
        self.actions.append(str(action))

    async def send_message_draft(self, chat_id, draft_id, **kwargs) -> None:
        self.drafts.append(chat_id)

    async def download(self, file_id: str) -> BytesIO:
        self.downloads.append(file_id)
        return BytesIO(b"photo-bytes")

    async def send_sticker(self, chat_id, file_id, **kwargs) -> None:
        return None

    async def set_message_reaction(self, chat_id, message_id, reaction=None, **kwargs) -> bool:
        return True


class Sink:
    def __init__(self, inner: Message) -> None:
        self._inner = inner
        self.replies: list[str] = []
        self.chat = inner.chat

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    async def reply(self, text: str, **kwargs):
        self.replies.append(text)
        return _message(message_id=500 + len(self.replies), text=text)

    async def answer_photo(self, *args, **kwargs):
        return None


async def _handle(turns, bot: RecordingBot, message: Message, **kwargs) -> Sink:
    sink = Sink(message)
    await handle_message(
        sink,  # type: ignore[arg-type]
        bot,  # type: ignore[arg-type]
        IDENTITY,
        turns,
        StickerCatalog.load(),
        StickerCooldown(),
        FakeAnime(),
        **kwargs,
    )
    return sink


@pytest.mark.asyncio
async def test_ignored_group_line_shows_no_typing(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    for index, text in enumerate(("сьогодні тихо в залі", "ну ти й падлюка", "Йоко Оно співає")):
        sink = await _handle(turns, bot, _message(message_id=20 + index, text=text))
        assert sink.replies == [], text
    assert bot.actions == []
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_opted_out_named_line_shows_no_typing(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    privacy = PrivacyService(users)
    await privacy.set_opt_out(7, True)
    turns, reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    sink = await _handle(turns, bot, _photo(caption="Юко, що на фото?"), privacy=privacy)
    assert sink.replies == []
    assert bot.actions == []
    assert bot.downloads == []
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_named_group_line_shows_typing(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    sink = await _handle(turns, bot, _message(text="Юко, привіт"))
    assert sink.replies
    assert bot.actions and bot.actions[0] == "typing"
    assert reply.calls == 1


@pytest.mark.asyncio
async def test_silent_photo_is_not_downloaded(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    sink = await _handle(turns, bot, _photo())
    assert sink.replies == []
    assert bot.downloads == []
    assert bot.actions == []
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_named_photo_downloads_once_gate_opens(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    await _handle(turns, bot, _photo(caption="Юко, що на фото?"))
    assert bot.downloads == ["large"]
    assert bot.actions[:2] == ["typing", "upload_photo"]
    assert reply.last_images == (b"photo-bytes",)


@pytest.mark.asyncio
async def test_follow_up_downloads_a_silent_nearby_photo_on_demand(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    await _handle(turns, bot, _photo(message_id=30))
    assert bot.downloads == []

    await _handle(turns, bot, _message(message_id=31, text="Юко, що на фото?"))
    assert bot.downloads == ["large"]
    assert reply.last_images == (b"photo-bytes",)


@pytest.mark.asyncio
async def test_follow_up_loads_nearby_photo_when_ask_has_a_filler_word(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    await _handle(turns, bot, _photo(message_id=32))
    assert bot.downloads == []

    await _handle(turns, bot, _message(message_id=33, text="Юко, що на цьому фото?"))
    assert bot.downloads == ["large"]
    assert reply.last_images == (b"photo-bytes",)
    assert "Analyze the image" in reply.last_user_text


@pytest.mark.asyncio
async def test_identity_line_does_not_reload_a_silent_nearby_photo(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    await _handle(turns, bot, _photo(message_id=50))
    assert bot.downloads == []

    sink = await _handle(turns, bot, _message(message_id=51, text="Юко це ти"))
    assert bot.downloads == []
    assert reply.last_images == ()
    assert reply.calls == 1
    assert sink.replies
    assert "Analyze the image" not in reply.last_user_text
    assert "picture was unavailable" not in reply.last_user_text
    assert "No image is attached to this turn" in reply.last_user_text
    assert "invent what a picture shows" in reply.last_system


@pytest.mark.asyncio
async def test_photo_identity_follow_up_still_downloads_nearby_photo(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    await _handle(turns, bot, _photo(message_id=52))
    await _handle(turns, bot, _message(message_id=53, text="Юко, на фото ти?"))
    assert bot.downloads == ["large"]
    assert reply.last_images == (b"photo-bytes",)


@pytest.mark.asyncio
async def test_reply_to_photo_with_identity_tag_still_downloads(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    photo = _photo(message_id=54)
    await _handle(
        turns,
        bot,
        _message(message_id=55, text="Юко це ти", reply_to_message=photo),
    )
    assert bot.downloads == ["large"]
    assert reply.last_images == (b"photo-bytes",)


@pytest.mark.asyncio
async def test_follow_up_skips_an_oversized_nearby_photo(sessions) -> None:
    turns, reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    huge = [PhotoSize(file_id="huge", file_unique_id="h", width=80, height=80, file_size=10**9)]
    await _handle(turns, bot, _photo(message_id=40, photo=huge))
    await _handle(turns, bot, _message(message_id=41, text="Юко, що на фото?"))
    assert bot.downloads == []
    assert reply.last_images == ()


@pytest.mark.asyncio
async def test_private_draft_waits_for_the_gate(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    privacy = PrivacyService(users)
    await privacy.set_opt_out(7, True)
    turns, _reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    dm = Chat(id=7, type="private")
    await _handle(turns, bot, _message(chat=dm, text="привіт"), privacy=privacy)
    assert bot.drafts == []
    assert bot.actions == []

    await privacy.set_opt_out(7, False)
    await _handle(turns, bot, _message(chat=dm, message_id=11, text="привіт"), privacy=privacy)
    assert bot.drafts == [7]
    assert bot.actions[0] == "typing"
