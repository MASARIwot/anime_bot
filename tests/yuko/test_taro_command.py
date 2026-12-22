"""Public /taro deals the same hash-seeded spread as the phrase ask."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.methods import SendMessage, SendPhoto
from aiogram.types import Chat, Message, Update, User

from yuko.i18n import uk
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.commands import CommandService
from yuko.services.privacy import PrivacyService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.tarot import TarotSpreadService
from yuko.domain.turn import ReplyDraft, TurnResult
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers import commands, messages
from tests.yuko.fakes import FakeIntent, FakeReply
from tests.yuko.helpers import build_turns, stepping_clock

REPLY_SEED = "що буде з цією справою"


class _RecordingSession:
    def __init__(self) -> None:
        self.photos: list[str] = []
        self.texts: list[str] = []
        self.markups: list[object] = []
        self.methods: list[str] = []
        self.drafts: list[str] = []
        self._next_id = 100

    async def __call__(self, bot, method, timeout=None):
        self._next_id += 1
        self.methods.append(type(method).__name__)
        if type(method).__name__ == "SendMessageDraft":
            self.drafts.append(getattr(method, "text", None) or "")
        chat_id = int(getattr(method, "chat_id", 0) or 0)
        chat_type = "private" if chat_id > 0 else "supergroup"
        chat = Chat(id=chat_id, type=chat_type, title="Кафе")
        if isinstance(method, SendPhoto):
            self.photos.append(method.caption or "")
            self.markups.append(method.reply_markup)
            return Message(
                message_id=self._next_id,
                date=datetime.now(timezone.utc),
                chat=chat,
                caption=method.caption,
            )
        if isinstance(method, SendMessage):
            self.texts.append(method.text or "")
            return Message(
                message_id=self._next_id,
                date=datetime.now(timezone.utc),
                chat=chat,
                text=method.text,
            )
        return True

    async def close(self) -> None:
        return None


def _detach_routers() -> None:
    commands.router._parent_router = None
    messages.router._parent_router = None


@pytest.fixture
async def dispatcher(sessions):
    _detach_routers()
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    command_service = CommandService(
        users=users,
        privacy=PrivacyService(users),
        menu=PostgresMenuRepository(sessions),
        ops=PostgresOpsRepository(sessions),
        moderation=PostgresModerationRepository(sessions),
    )
    dp = Dispatcher()
    dp["bot_identity"] = BotIdentity(id=106101106, username="mvsyukobot")
    dp["commands"] = command_service
    dp["tarot_spread"] = TarotSpreadService(
        pending=PostgresPendingActionRepository(sessions), clock=stepping_clock()
    )
    dp["turns"] = SimpleNamespace(
        record_sent_reply=AsyncMock(),
        remember_tarot_spread=AsyncMock(),
        handle=AsyncMock(
            return_value=TurnResult(
                kind="silence",
                chat_id=-1001393208724,
                user_id=7,
                language="uk",
            )
        ),
    )
    dp["stickers"] = StickerCatalog.load()
    dp["sticker_cooldown"] = StickerCooldown()
    dp["memory"] = None
    dp["privacy"] = None
    dp.include_router(commands.router)
    dp.include_router(messages.router)
    yield dp
    _detach_routers()


@pytest.fixture
def bot():
    session = _RecordingSession()
    client = Bot(
        token="123456:TESTTOKENTESTTOKENTESTTOKEN12",
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    client.session = session  # type: ignore[assignment]
    client._me = SimpleNamespace(id=106101106, username="mvsyukobot", active_usernames=None)
    client._session_recorder = session  # type: ignore[attr-defined]
    return client


def _message(
    *,
    text: str,
    chat_id: int,
    chat_type: str,
    reply_text: str | None = None,
    language_code: str = "en",
    message_id: int = 41,
) -> Message:
    reply = None
    if reply_text is not None:
        reply = Message(
            message_id=40,
            date=datetime.now(timezone.utc),
            chat=Chat(id=chat_id, type=chat_type, title="Кафе"),
            from_user=User(id=8, is_bot=False, first_name="Іра", language_code="uk"),
            text=reply_text,
        )
    return Message(
        message_id=message_id,
        date=datetime.now(timezone.utc),
        chat=Chat(id=chat_id, type=chat_type, title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code=language_code),
        text=text,
        reply_to_message=reply,
    )


async def _feed(
    dispatcher: Dispatcher, bot: Bot, message: Message
) -> tuple[list[str], list[str]]:
    recorder: _RecordingSession = bot._session_recorder  # type: ignore[attr-defined]
    recorder.photos.clear()
    recorder.texts.clear()
    recorder.markups.clear()
    await dispatcher.feed_update(bot, Update(update_id=1, message=message.as_(bot)))
    return list(recorder.photos), list(recorder.texts)


def _assert_uk_spread(photos: list[str], texts: list[str]) -> None:
    assert len(photos) == 1
    assert photos[0].startswith("<b>Минуле — ")
    assert "<b>Разом:</b> " in photos[0]
    assert " → " in photos[0].split("<b>Разом:</b> ", 1)[1]
    # With a question the step moves from «Разом» into the answer line, once.
    assert ("Наступний крок:" in photos[0]) != ("тож головне — " in photos[0])
    assert "минуле — " not in photos[0]
    assert texts == []


@pytest.mark.asyncio
async def test_taro_deals_in_a_group_and_a_dm(dispatcher: Dispatcher, bot: Bot) -> None:
    group_photos, group_texts = await _feed(
        dispatcher,
        bot,
        _message(text="/taro", chat_id=-1001393208724, chat_type="supergroup"),
    )
    _assert_uk_spread(group_photos, group_texts)
    recorder: _RecordingSession = bot._session_recorder  # type: ignore[attr-defined]
    assert recorder.markups and recorder.markups[0] is not None
    dm_photos, dm_texts = await _feed(
        dispatcher,
        bot,
        _message(text="/taro", chat_id=7, chat_type="private", language_code="uk"),
    )
    _assert_uk_spread(dm_photos, dm_texts)


@pytest.mark.asyncio
async def test_taro_day_deals_the_card_of_the_day_and_keeps_it_for_follow_ups(
    dispatcher: Dispatcher, bot: Bot
) -> None:
    photos, texts = await _feed(
        dispatcher,
        bot,
        _message(text="/taro day", chat_id=7, chat_type="private", language_code="uk"),
    )
    assert texts == []
    assert len(photos) == 1
    assert photos[0].startswith("<b>Карта дня — ")
    remember = dispatcher["turns"].remember_tarot_spread
    remember.assert_awaited_once()
    view = remember.await_args.args[1]
    assert view.history_text.startswith("Карта дня:")


@pytest.mark.asyncio
async def test_taro_works_in_staff_chats(dispatcher: Dispatcher, bot: Bot, settings) -> None:
    for chat_id in (settings.maintenance_chat_id, settings.moderation_chat_id):
        photos, texts = await _feed(
            dispatcher,
            bot,
            _message(text="/taro", chat_id=chat_id, chat_type="supergroup"),
        )
        _assert_uk_spread(photos, texts)


@pytest.mark.asyncio
async def test_live_mention_deals_and_foreign_mention_stays_silent(
    dispatcher: Dispatcher, bot: Bot
) -> None:
    live_photos, live_texts = await _feed(
        dispatcher,
        bot,
        _message(text="/taro@mvsyukobot", chat_id=-1001393208724, chat_type="supergroup"),
    )
    _assert_uk_spread(live_photos, live_texts)
    foreign_photos, foreign_texts = await _feed(
        dispatcher,
        bot,
        _message(text="/taro@melvoice_bot", chat_id=-1001393208724, chat_type="supergroup"),
    )
    assert foreign_photos == []
    assert foreign_texts == []


@pytest.mark.asyncio
async def test_each_bare_taro_deals_a_new_spread(dispatcher: Dispatcher, bot: Bot) -> None:
    captions = []
    for message_id in (61, 62, 63):
        photos, texts = await _feed(
            dispatcher,
            bot,
            _message(
                text="/taro",
                chat_id=-1001393208724,
                chat_type="supergroup",
                message_id=message_id,
            ),
        )
        _assert_uk_spread(photos, texts)
        captions.append(photos[0])
    assert len(set(captions)) == 3


@pytest.mark.asyncio
async def test_reply_taro_seeds_from_the_replied_message(
    dispatcher: Dispatcher, bot: Bot
) -> None:
    replied_photos, replied_texts = await _feed(
        dispatcher,
        bot,
        _message(
            text="/taro",
            chat_id=-1001393208724,
            chat_type="supergroup",
            reply_text=REPLY_SEED,
        ),
    )
    same_photos, same_texts = await _feed(
        dispatcher,
        bot,
        _message(
            text="/taro@mvsyukobot",
            chat_id=-1001393208724,
            chat_type="supergroup",
            reply_text=REPLY_SEED,
        ),
    )
    plain_photos, plain_texts = await _feed(
        dispatcher,
        bot,
        _message(text="/taro", chat_id=-1001393208724, chat_type="supergroup"),
    )
    _assert_uk_spread(replied_photos, replied_texts)
    assert replied_photos == same_photos
    assert replied_texts == same_texts
    assert replied_photos != plain_photos


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phrase", "chat_id", "chat_type"),
    [
        ("Юко розкидай таро", -1001393208724, "supergroup"),
        ("Юко, кинь таро", -1001393208724, "supergroup"),
        ("Юко зроби мені таро", -1001393208724, "supergroup"),
        ("розкидай таро", 7, "private"),
    ],
)
async def test_ukrainian_scatter_phrase_sends_the_spread_not_free_text(
    sessions, bot: Bot, phrase: str, chat_id: int, chat_type: str
) -> None:
    _detach_routers()
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    turns, reply, intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent("none"),
        reply=FakeReply(ReplyDraft(text="MODEL_FAKE_SPREAD", language="uk")),
    )
    tarot = TarotSpreadService(
        pending=PostgresPendingActionRepository(sessions), clock=stepping_clock()
    )
    turns._tarot_spread = tarot
    dp = Dispatcher()
    dp["bot_identity"] = BotIdentity(id=106101106, username="mvsyukobot")
    dp["turns"] = turns
    dp["tarot_spread"] = tarot
    dp["stickers"] = StickerCatalog.load()
    dp["sticker_cooldown"] = StickerCooldown()
    dp["memory"] = None
    dp["privacy"] = None
    dp.include_router(messages.router)
    photos, texts = await _feed(
        dp,
        bot,
        _message(
            text=phrase,
            chat_id=chat_id,
            chat_type=chat_type,
            language_code="uk",
        ),
    )
    _detach_routers()
    _assert_uk_spread(photos, texts)
    recorder: _RecordingSession = bot._session_recorder  # type: ignore[attr-defined]
    assert recorder.markups and recorder.markups[0] is not None
    assert not any(draft.strip() for draft in recorder.drafts)
    assert "MODEL_FAKE_SPREAD" not in "".join(photos + texts)
    assert reply.calls == 0
    assert intent.calls == 0


@pytest.mark.asyncio
async def test_phrase_spread_still_reaches_the_turn_pipeline(
    dispatcher: Dispatcher, bot: Bot
) -> None:
    await _feed(
        dispatcher,
        bot,
        _message(
            text="Розклади карти таро",
            chat_id=-1001393208724,
            chat_type="supergroup",
            language_code="uk",
        ),
    )
    dispatcher["turns"].handle.assert_awaited()
    asked = dispatcher["turns"].handle.await_args.args[0]
    assert asked.text == "Розклади карти таро"


@pytest.mark.asyncio
async def test_help_lists_taro() -> None:
    assert "/taro" in uk.HELP_GROUP
    assert "/taro" in uk.HELP_PRIVATE
