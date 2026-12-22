from __future__ import annotations

from datetime import datetime

import pytest
from aiogram.types import Chat, Message, User

from tests.yuko.helpers import build_turns
from yuko.repositories.users import PostgresUserRepository
from yuko.services.commands import CommandService
from yuko.services.privacy import PrivacyService
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.telegram.context import (
    BotIdentity,
    command_aimed_elsewhere,
    command_target,
    turn_request_from_message,
)
from yuko.telegram.handlers.messages import handle_message
from yuko.telegram.presenters.escaping import prepared_text
from yuko.services.stickers import StickerCatalog, StickerCooldown
from tests.yuko.fakes import FakeAnime, FakeWeb


def _message(**overrides) -> Message:
    payload = dict(
        message_id=10,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Кафе"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        text="Юко, привіт",
    )
    payload.update(overrides)
    return Message(**payload)


def test_turn_request_keeps_mentions_and_thread_out_of_telegram_types() -> None:
    message = _message()
    request = turn_request_from_message(message, bot=BotIdentity(id=99, username="yuko_bot"))
    assert request.chat_id == -100
    assert request.user_id == 7
    assert request.bot_username == "yuko_bot"
    assert request.text == "Юко, привіт"
    assert request.thread_id == 0


def test_command_aimed_at_another_bot_is_detected() -> None:
    name, target = command_target("/help@other_bot")
    assert name == "help"
    assert target == "other_bot"
    name, target = command_target("/help")
    assert target is None


def test_command_mention_must_match_live_bot_username() -> None:
    live = BotIdentity(id=106101106, username="mvsyukobot")
    assert not command_aimed_elsewhere("/docs", live)
    assert not command_aimed_elsewhere("/capabilities", live)
    assert not command_aimed_elsewhere("/stats@mvsyukobot", live)
    assert not command_aimed_elsewhere("/memory@MVSYukoBot", live)
    assert not command_aimed_elsewhere("/taro@mvsyukobot", live)
    assert command_aimed_elsewhere("/docs@melvoice_bot", live)
    assert command_aimed_elsewhere("/capabilities@melvoice_bot", live)
    assert command_aimed_elsewhere("/stats@melvoice_bot", live)
    assert command_aimed_elsewhere("/memory@melvoice_bot", live)
    assert command_aimed_elsewhere("/taro@melvoice_bot", live)


class FakeBot:
    def __init__(self) -> None:
        self.sent: list[tuple] = []

    async def send_chat_action(self, chat_id, action) -> None:
        self.sent.append(("action", chat_id, str(action)))

    async def send_sticker(self, chat_id, file_id, **kwargs) -> None:
        self.sent.append(("sticker", chat_id, file_id))

    async def set_message_reaction(self, chat_id, message_id, reaction=None, **kwargs) -> None:
        self.sent.append(("reaction", chat_id, message_id, reaction, kwargs))


class RecordingMessage(Message):
    pass


@pytest.mark.asyncio
async def test_unknown_command_is_ignored(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    message = _message(text="/notacommand")

    class Sink:
        def __init__(self, inner: Message) -> None:
            self._inner = inner
            self.replies: list[str] = []

        def __getattr__(self, name: str):
            return getattr(self._inner, name)

        async def reply(self, text: str, **kwargs):
            self.replies.append(text)
            return _message(message_id=99, text=text)

        async def answer_photo(self, *args, **kwargs):
            return None

    sink = Sink(message)
    await handle_message(
        sink,  # type: ignore[arg-type]
        FakeBot(),  # type: ignore[arg-type]
        BotIdentity(id=99, username="yuko_bot"),
        turns,
        StickerCatalog.load(),
        StickerCooldown(),
        FakeAnime(),
    )
    assert sink.replies == []
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_message_from_another_bot_is_ignored(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=55, first_name="SpamBot")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    message = _message(
        from_user=User(id=55, is_bot=True, first_name="SpamBot", username="spam_bot"),
        text="Юко, привіт",
    )

    class Sink:
        def __init__(self, inner: Message) -> None:
            self._inner = inner
            self.replies: list[str] = []

        def __getattr__(self, name: str):
            return getattr(self._inner, name)

        async def reply(self, text: str, **kwargs):
            self.replies.append(text)
            return _message(message_id=99, text=text)

    sink = Sink(message)
    await handle_message(
        sink,  # type: ignore[arg-type]
        FakeBot(),  # type: ignore[arg-type]
        BotIdentity(id=99, username="yuko_bot"),
        turns,
        StickerCatalog.load(),
        StickerCooldown(),
        FakeAnime(),
    )
    assert sink.replies == []
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_handler_escapes_model_text(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    from yuko.domain.turn import ReplyDraft
    from tests.yuko.fakes import FakeReply

    turns, _reply, _intent, _vibe = await build_turns(
        sessions, reply=FakeReply(ReplyDraft(text="<b>не html</b>"))
    )
    message = _message(text="Юко, привіт")

    class Sink:
        def __init__(self, inner: Message) -> None:
            self._inner = inner
            self.replies: list[str] = []
            self.chat = inner.chat

        def __getattr__(self, name: str):
            return getattr(self._inner, name)

        async def reply(self, text: str, **kwargs):
            self.replies.append(text)
            return _message(message_id=77, text=text)

        async def answer_photo(self, *args, **kwargs):
            return None

    sink = Sink(message)
    await handle_message(
        sink,  # type: ignore[arg-type]
        FakeBot(),  # type: ignore[arg-type]
        BotIdentity(id=99, username="yuko_bot"),
        turns,
        StickerCatalog.load(),
        StickerCooldown(),
        FakeAnime(),
    )
    # Telegram-safe tags from the model are kept (not double-escaped to literals).
    assert sink.replies == [prepared_text("<b>не html</b>", already_html=False)]
    assert sink.replies[0] == "<b>не html</b>"


@pytest.mark.asyncio
async def test_commands_work_for_opted_out_user(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    commands = CommandService(
        users=users,
        privacy=PrivacyService(users),
        menu=PostgresMenuRepository(sessions),
        ops=PostgresOpsRepository(sessions),
        moderation=PostgresModerationRepository(sessions),
        anime=FakeAnime(),
        web=FakeWeb(),
    )
    await commands.opt_out(7, "uk")
    user = await users.get(7)
    assert user is not None and user.opted_out is True
    privacy = await commands.privacy("uk")
    assert "приватності" in privacy or "Конфіденційність" in privacy
    await commands.opt_in(7, "uk")
    user = await users.get(7)
    assert user is not None and user.opted_out is False
    idea, body = await commands.idea(user_id=7, chat_id=-100, body="більше матчі", language="uk")
    assert body == "більше матчі"
    assert idea
    menu = await commands.menu("uk")
    assert menu
    news = await commands.news("en")
    assert "Frieren" in news
    search = await commands.search("matcha", "en")
    assert '<a href="https://example.test">' in search or '<a href="http://example.test">' in search
    assert ">1. Result</b></a>" in search or ">1. Result</a>" in search
    # Title is the clickable text; do not dump a bare URL line under each hit.
    assert search.count("https://example.test") == 1
    assert "\nhttps://example.test" not in search
    screen = await commands.search_screen("matcha", "en")
    assert screen.rich is not None
    assert screen.rich.kind == "search"
    assert screen.rich.sections[0].results == (("Result", "https://example.test", "matcha"),)
    assert screen.rich.sections[0].items == ()
    assert screen.rich.sections[0].links == ()
    start = await commands.start(chat_type="private", language="uk", payload="settings")
    assert "Юко" in start or "Yuko" in start
    help_group = await commands.help(chat_type="supergroup", language="uk")
    assert "особистих" in help_group
