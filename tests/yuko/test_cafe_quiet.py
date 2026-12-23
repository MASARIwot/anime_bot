from __future__ import annotations

from datetime import datetime

import pytest
from aiogram.types import (
    Chat,
    ChatMemberLeft,
    ChatMemberMember,
    ChatMemberUpdated,
    Message,
    ReactionTypeEmoji,
    User,
)

from tests.yuko.helpers import build_turns
from yuko.domain.cafe import HELLO_REACTION, PAID_REACTION, THANKS_REACTION, QuietReaction
from yuko.i18n import en, uk
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.cafe_quiet import classify_quiet_reaction, join_greeting_text
from yuko.services.ops import OpsService
from yuko.services.privacy import PrivacyService
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.membership import (
    on_chat_member,
    on_new_chat_members,
    reset_join_watch,
)
from yuko.telegram.handlers.messages import handle_message
from yuko.telegram.presenters.reaction import set_quiet_reaction
from tests.yuko.fakes import FakeAnime


CAFE_ID = -5530821534


def _message(**overrides) -> Message:
    payload = dict(
        message_id=10,
        date=datetime(2026, 12, 19, 16, 0, 0),
        chat=Chat(id=CAFE_ID, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        text="привіт",
    )
    payload.update(overrides)
    return Message(**payload)


class RecordingBot:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []
        self.reactions: list[dict] = []

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text))
        return None

    async def send_chat_action(self, chat_id, action) -> None:
        return None

    async def set_message_reaction(self, chat_id, message_id, reaction=None, is_big=None, **kwargs):
        self.reactions.append(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "reaction": list(reaction or []),
                "is_big": is_big,
                "kwargs": kwargs,
            }
        )
        return True

    async def decline_chat_join_request(self, chat_id, user_id):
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
        return _message(message_id=99, text=text)

    async def answer_photo(self, *args, **kwargs):
        return None


def test_hello_and_thanks_get_one_free_reaction() -> None:
    hello = classify_quiet_reaction("Привіт, Юко!")
    thanks = classify_quiet_reaction("Дякую")
    assert hello is not None and hello.kind == "hello" and hello.emoji == HELLO_REACTION
    assert thanks is not None and thanks.kind == "thanks" and thanks.emoji == THANKS_REACTION
    assert classify_quiet_reaction("дякую за каву") is not None
    assert classify_quiet_reaction("thanks") is not None
    assert classify_quiet_reaction("hello") is not None


def test_ordinary_lines_stay_without_a_reaction() -> None:
    assert classify_quiet_reaction("що взяти з меню") is None
    assert classify_quiet_reaction("як сказати привіт японською") is None
    assert classify_quiet_reaction("привіт, що сьогодні випити?") is None
    assert classify_quiet_reaction("/menu") is None
    assert classify_quiet_reaction("сьогодні дивимось Фрірен і п'ємо лате після роботи") is None
    assert classify_quiet_reaction("") is None


def test_quiet_reaction_rejects_paid_and_unknown_emoji() -> None:
    with pytest.raises(ValueError):
        QuietReaction(kind="hello", emoji=PAID_REACTION)
    with pytest.raises(ValueError):
        QuietReaction(kind="hello", emoji="👋")
    with pytest.raises(ValueError):
        QuietReaction(kind="thanks", emoji=HELLO_REACTION)


def test_join_greeting_is_ukrainian() -> None:
    text = join_greeting_text("Оля")
    assert text == uk.JOIN_GREETING.format(name="Оля")
    assert text.startswith("Привіт, Оля")
    assert "Юко" in text
    english = join_greeting_text("Olia", language="en")
    assert english == en.JOIN_GREETING.format(name="Olia")
    assert english.startswith("Hi, Olia")
    assert "Yuko" in english


@pytest.mark.asyncio
async def test_set_quiet_reaction_sends_one_free_emoji() -> None:
    bot = RecordingBot()
    assert await set_quiet_reaction(bot, chat_id=CAFE_ID, message_id=10, emoji=HELLO_REACTION)  # type: ignore[arg-type]
    assert len(bot.reactions) == 1
    call = bot.reactions[0]
    assert call["chat_id"] == CAFE_ID
    assert call["message_id"] == 10
    assert call["is_big"] is False
    assert len(call["reaction"]) == 1
    emoji = call["reaction"][0]
    assert isinstance(emoji, ReactionTypeEmoji)
    assert emoji.emoji == HELLO_REACTION
    assert emoji.type == "emoji"

    bot.reactions.clear()
    assert await set_quiet_reaction(bot, chat_id=CAFE_ID, message_id=10, emoji=PAID_REACTION) is False  # type: ignore[arg-type]
    assert bot.reactions == []


@pytest.mark.asyncio
async def test_hello_reacts_and_ordinary_chat_does_not(sessions) -> None:
    turns, _reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    identity = BotIdentity(id=99, username="yuko_bot")
    catalog = StickerCatalog.load()
    cooldown = StickerCooldown()

    await handle_message(
        Sink(_message(text="привіт")),  # type: ignore[arg-type]
        bot,  # type: ignore[arg-type]
        identity,
        turns,
        catalog,
        cooldown,
        FakeAnime(),
    )
    assert len(bot.reactions) == 1
    assert bot.reactions[0]["reaction"][0].emoji == HELLO_REACTION

    bot.reactions.clear()
    await handle_message(
        Sink(_message(message_id=11, text="сьогодні тихо в залі")),  # type: ignore[arg-type]
        bot,  # type: ignore[arg-type]
        identity,
        turns,
        catalog,
        cooldown,
        FakeAnime(),
    )
    assert bot.reactions == []

    await handle_message(
        Sink(_message(message_id=12, text="дякую")),  # type: ignore[arg-type]
        bot,  # type: ignore[arg-type]
        identity,
        turns,
        catalog,
        cooldown,
        FakeAnime(),
    )
    assert len(bot.reactions) == 1
    assert bot.reactions[0]["reaction"][0].emoji == THANKS_REACTION


@pytest.mark.asyncio
async def test_opted_out_hello_is_not_reacted(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    privacy = PrivacyService(users)
    await privacy.set_opt_out(7, True)
    turns, _reply, _intent, _vibe = await build_turns(sessions)
    bot = RecordingBot()
    await handle_message(
        Sink(_message(text="привіт")),  # type: ignore[arg-type]
        bot,  # type: ignore[arg-type]
        BotIdentity(id=99, username="yuko_bot"),
        turns,
        StickerCatalog.load(),
        StickerCooldown(),
        FakeAnime(),
        privacy=privacy,
    )
    assert bot.reactions == []


@pytest.mark.asyncio
async def test_human_join_greets_in_ukrainian(sessions, settings) -> None:
    reset_join_watch()
    ops = OpsService(PostgresOpsRepository(sessions), settings)
    bot = RecordingBot()
    human = _message(
        message_id=21,
        text=None,
        new_chat_members=[User(id=7, is_bot=False, first_name="Оля")],
        from_user=User(id=1, is_bot=False, first_name="Admin"),
    )
    await on_new_chat_members(
        human,
        bot,  # type: ignore[arg-type]
        ops,
        BotIdentity(id=99, username="yuko_bot"),
        settings,
    )
    cafe_posts = [item for item in bot.sent if item[0] == CAFE_ID]
    alarm_posts = [item for item in bot.sent if item[0] == settings.alarm_chat_id]
    assert len(cafe_posts) == 1
    greeting = cafe_posts[0][1]
    assert greeting == uk.JOIN_GREETING.format(name="Оля")
    assert "Юко" in greeting
    assert greeting.count(".") + greeting.count("~") >= 1
    assert alarm_posts == []
    assert settings.moderation_chat_id not in {chat_id for chat_id, _text in bot.sent}


@pytest.mark.asyncio
async def test_bot_join_alarms_and_is_not_greeted(sessions, settings) -> None:
    reset_join_watch()
    ops = OpsService(PostgresOpsRepository(sessions), settings)
    bot = RecordingBot()
    bot_join = _message(
        message_id=22,
        text=None,
        new_chat_members=[User(id=555, is_bot=True, first_name="SpamBot", username="spam_bot")],
        from_user=User(id=1, is_bot=False, first_name="Admin"),
    )
    await on_new_chat_members(
        bot_join,
        bot,  # type: ignore[arg-type]
        ops,
        BotIdentity(id=99, username="yuko_bot"),
        settings,
    )
    assert [item for item in bot.sent if item[0] == CAFE_ID] == []
    assert bot.sent and bot.sent[0][0] == settings.alarm_chat_id
    assert "SpamBot" in bot.sent[0][1]


@pytest.mark.asyncio
async def test_join_burst_alarms_and_skips_greeting(sessions, settings) -> None:
    reset_join_watch()
    ops = OpsService(PostgresOpsRepository(sessions), settings)
    bot = RecordingBot()
    identity = BotIdentity(id=99, username="yuko_bot")
    members = [User(id=100 + index, is_bot=False, first_name=f"Гість{index}") for index in range(8)]
    burst = _message(
        message_id=23,
        text=None,
        new_chat_members=members,
        from_user=User(id=1, is_bot=False, first_name="Admin"),
    )
    await on_new_chat_members(burst, bot, ops, identity, settings)  # type: ignore[arg-type]
    assert [item for item in bot.sent if item[0] == CAFE_ID] == []
    assert any(item[0] == settings.alarm_chat_id and "сплеск" in item[1] for item in bot.sent)


@pytest.mark.asyncio
async def test_duplicate_join_updates_greet_once(sessions, settings) -> None:
    reset_join_watch()
    ops = OpsService(PostgresOpsRepository(sessions), settings)
    bot = RecordingBot()
    identity = BotIdentity(id=99, username="yuko_bot")
    human = User(id=7, is_bot=False, first_name="Оля")
    service = _message(
        message_id=24,
        text=None,
        new_chat_members=[human],
        from_user=User(id=1, is_bot=False, first_name="Admin"),
    )
    await on_new_chat_members(service, bot, ops, identity, settings)  # type: ignore[arg-type]
    event = ChatMemberUpdated(
        chat=Chat(id=CAFE_ID, type="supergroup", title="Кафе"),
        from_user=User(id=1, is_bot=False, first_name="Admin"),
        date=datetime(2026, 12, 19, 16, 1, 0),
        old_chat_member=ChatMemberLeft(user=human, status="left"),
        new_chat_member=ChatMemberMember(user=human, status="member"),
    )
    await on_chat_member(event, bot, ops, identity, settings)  # type: ignore[arg-type]
    cafe_posts = [item for item in bot.sent if item[0] == CAFE_ID]
    assert len(cafe_posts) == 1


@pytest.mark.asyncio
async def test_yuko_own_join_is_not_greeted(sessions, settings) -> None:
    reset_join_watch()
    ops = OpsService(PostgresOpsRepository(sessions), settings)
    bot = RecordingBot()
    own = _message(
        message_id=25,
        text=None,
        new_chat_members=[User(id=99, is_bot=True, first_name="Yuko")],
        from_user=User(id=1, is_bot=False, first_name="Admin"),
    )
    await on_new_chat_members(
        own,
        bot,  # type: ignore[arg-type]
        ops,
        BotIdentity(id=99, username="yuko_bot"),
        settings,
    )
    assert bot.sent == []


@pytest.mark.asyncio
async def test_join_name_is_escaped(sessions, settings) -> None:
    reset_join_watch()
    ops = OpsService(PostgresOpsRepository(sessions), settings)
    bot = RecordingBot()
    human = _message(
        message_id=26,
        text=None,
        new_chat_members=[User(id=8, is_bot=False, first_name="<Оля>")],
        from_user=User(id=1, is_bot=False, first_name="Admin"),
    )
    await on_new_chat_members(
        human,
        bot,  # type: ignore[arg-type]
        ops,
        BotIdentity(id=99, username="yuko_bot"),
        settings,
    )
    cafe_posts = [item for item in bot.sent if item[0] == CAFE_ID]
    assert cafe_posts
    assert "<Оля>" not in cafe_posts[0][1]
    assert "&lt;Оля&gt;" in cafe_posts[0][1]
