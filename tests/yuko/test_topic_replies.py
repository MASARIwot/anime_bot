"""Replies and callback media in forum topics reach the topic (issues #157, #162).

aiogram's ``Message`` shortcuts already fill ``message_thread_id`` for topic
messages, so these tests drive real aiogram objects instead of fakes.
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest
from aiogram import Bot
from aiogram.methods import SendMessage, SendPhoto, SendSticker, TelegramMethod
from aiogram.types import CallbackQuery, Chat, Message, User

from yuko.domain.turn import OutgoingMessage, TurnResult
from yuko.domain.view import CallbackOutcome, PresentMode, Screen
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.callbacks import handle_callback
from yuko.telegram.presenters.send import send_screen, send_turn_result

TOPIC = 5
CHAT = -1001


class _RecordingBot(Bot):
    """A real Bot whose requests are recorded instead of sent."""

    def __init__(self) -> None:
        super().__init__("42:topic-test")
        self.sent: list[TelegramMethod] = []

    async def __call__(self, method, request_timeout=None):
        self.sent.append(method)
        return Message(
            message_id=100 + len(self.sent),
            date=datetime.now(),
            chat=Chat(id=CHAT, type="supergroup", is_forum=True),
            message_thread_id=TOPIC,
            is_topic_message=True,
        )

    async def send_chat_action(self, *args, **kwargs) -> bool:
        return True


class _PhotoRejectingBot(_RecordingBot):
    async def __call__(self, method, request_timeout=None):
        if isinstance(method, SendPhoto):
            self.sent.append(method)
            raise RuntimeError("wrong file identifier/HTTP URL specified")
        return await super().__call__(method, request_timeout)


class _Turns:
    async def record_sent_reply(self, **kwargs) -> None:
        return None


def _topic_message(bot: Bot) -> Message:
    return Message(
        message_id=1,
        date=datetime.now(),
        chat=Chat(id=CHAT, type="supergroup", is_forum=True),
        message_thread_id=TOPIC,
        is_topic_message=True,
        text="привіт",
    ).as_(bot)


async def _deliver(bot: _RecordingBot, outgoing: OutgoingMessage, *, catalog=None, **result) -> None:
    await send_turn_result(
        bot=bot,
        message=_topic_message(bot),
        result=TurnResult(
            kind="reply",
            messages=(outgoing,),
            chat_id=CHAT,
            thread_id=TOPIC,
            user_id=7,
            chat_type="supergroup",
            **result,
        ),
        catalog=catalog or StickerCatalog.load(),
        cooldown=StickerCooldown(),
        turns=_Turns(),  # type: ignore[arg-type]
    )


def _threads(bot: _RecordingBot, kind: type[TelegramMethod]) -> list[int | None]:
    return [method.message_thread_id for method in bot.sent if isinstance(method, kind)]


@pytest.mark.asyncio
async def test_text_reply_lands_in_the_topic() -> None:
    bot = _RecordingBot()
    await _deliver(bot, OutgoingMessage(text="Ось відповідь у темі."))
    assert _threads(bot, SendMessage) == [TOPIC]


@pytest.mark.asyncio
async def test_photo_reply_lands_in_the_topic(tmp_path) -> None:
    photo = tmp_path / "card.png"
    photo.write_bytes(b"png")
    bot = _RecordingBot()
    await _deliver(bot, OutgoingMessage(text="Карта дня.", photo_path=str(photo)))
    assert _threads(bot, SendPhoto) == [TOPIC]


@pytest.mark.asyncio
async def test_poster_and_reply_land_in_the_topic() -> None:
    bot = _RecordingBot()
    await _deliver(
        bot,
        OutgoingMessage(text="Frieren — чудове аніме."),
        poster_title="Sousou no Frieren",
        poster_url="https://example.test/frieren.jpg",
    )
    assert _threads(bot, SendPhoto) == [TOPIC]
    assert _threads(bot, SendMessage) == [TOPIC]


@pytest.mark.asyncio
async def test_sticker_keeps_the_topic_on_the_bot_call() -> None:
    bot = _RecordingBot()
    stickers = SimpleNamespace(file_id_for=lambda mood: "sticker-file-id")
    await _deliver(bot, OutgoingMessage(text="Ня!"), catalog=stickers, sticker_mood="happy")
    assert _threads(bot, SendSticker) == [TOPIC]
    assert _threads(bot, SendMessage) == [TOPIC]


@pytest.mark.asyncio
async def test_screen_lands_in_the_topic() -> None:
    bot = _RecordingBot()
    sent = await send_screen(_topic_message(bot), Screen(text="Меню"))
    assert sent is not None
    assert _threads(bot, SendMessage) == [TOPIC]


class _Callbacks:
    """Stands in for ``CallbackService``: one poster outcome for any tap."""

    def __init__(self, outcome: CallbackOutcome) -> None:
        self._outcome = outcome

    def note_callback_arrival(self, *args, **kwargs) -> None:
        return None

    async def begin_catalog_callback(self, *args, **kwargs) -> None:
        return None

    async def handle(self, *args, **kwargs) -> CallbackOutcome:
        return self._outcome


async def _tap(bot: _RecordingBot, present: PresentMode) -> None:
    query = CallbackQuery(
        id="cb-topic",
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        chat_instance="cafe",
        message=_topic_message(bot),
        data="cb:token:open",
    ).as_(bot)
    outcome = CallbackOutcome(
        photo_url="https://example.test/frieren.jpg",
        photo_caption="Sousou no Frieren",
        follow_up="Ось деталі.",
        present=present,
    )
    await handle_callback(
        query,
        bot,
        _Callbacks(outcome),  # type: ignore[arg-type]
        BotIdentity(id=42, username="yuko_bot"),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("present", [PresentMode.STACK, PresentMode.REPLACE])
async def test_callback_poster_and_follow_up_land_in_the_topic(present: PresentMode) -> None:
    bot = _RecordingBot()
    await _tap(bot, present)
    assert _threads(bot, SendPhoto) == [TOPIC]
    assert _threads(bot, SendMessage) == [TOPIC]


@pytest.mark.asyncio
async def test_callback_text_fallback_lands_in_the_topic() -> None:
    bot = _PhotoRejectingBot()
    await _tap(bot, PresentMode.STACK)
    assert _threads(bot, SendPhoto) == [TOPIC]
    assert _threads(bot, SendMessage) == [TOPIC, TOPIC]
