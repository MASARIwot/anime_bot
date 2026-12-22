"""Bare /stats must survive the aiogram Command filter and reply in Maintenance."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.methods import SendMessage
from aiogram.types import Chat, Message, Update, User

from yuko.i18n import uk
from yuko.services.operator_gate import MaintenanceOperatorGate
from yuko.settings import ConfigLoader
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers import admin, messages


class _Stats:
    def __init__(self, gate: MaintenanceOperatorGate) -> None:
        self._gate = gate
        self.rendered = 0

    def allowed(self, *, user_id: int, chat_id: int) -> bool:
        return self._gate.allowed(user_id=user_id, chat_id=chat_id)

    async def render(self, *, language: str = "uk") -> str:
        self.rendered += 1
        self.language = language
        return "<b>Yuko /stats</b>"


class _RecordingSession:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def __call__(self, bot, method, timeout=None):
        if isinstance(method, SendMessage):
            self.texts.append(method.text or "")
            return Message(
                message_id=99,
                date=datetime.now(timezone.utc),
                chat=Chat(id=int(method.chat_id), type="group", title="Maintenance"),
                text=method.text,
            )
        return True

    async def close(self) -> None:
        return None


def _detach_routers() -> None:
    admin.router._parent_router = None
    messages.router._parent_router = None


@pytest.fixture
def dispatcher(settings: ConfigLoader):
    _detach_routers()
    gate = MaintenanceOperatorGate(settings)
    stats = _Stats(gate)
    dp = Dispatcher()
    dp["bot_identity"] = BotIdentity(id=106101106, username="mvsyukobot")
    dp["stats"] = stats
    dp["docs"] = SimpleNamespace()
    dp["commands"] = SimpleNamespace(language_for=AsyncMock(return_value="uk"))
    dp["turns"] = SimpleNamespace(handle=AsyncMock(side_effect=AssertionError("turn")))
    dp["stickers"] = SimpleNamespace()
    dp["sticker_cooldown"] = SimpleNamespace()
    dp["config"] = settings
    dp.include_router(admin.router)
    dp.include_router(messages.router)
    dp["_stats"] = stats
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


async def _feed(
    dispatcher: Dispatcher,
    bot: Bot,
    *,
    text: str,
    user_id: int,
    chat_id: int,
) -> list[str]:
    recorder: _RecordingSession = bot._session_recorder  # type: ignore[attr-defined]
    recorder.texts.clear()
    message = Message(
        message_id=10,
        date=datetime.now(timezone.utc),
        chat=Chat(id=chat_id, type="group", title="Yuko Test Maintenance"),
        from_user=User(id=user_id, is_bot=False, first_name="Адмін", language_code="uk"),
        text=text,
    ).as_(bot)
    await dispatcher.feed_update(bot, Update(update_id=1, message=message))
    return list(recorder.texts)


@pytest.mark.asyncio
async def test_bare_stats_from_admin_in_maintenance_replies(
    dispatcher: Dispatcher,
    bot: Bot,
    settings: ConfigLoader,
) -> None:
    replies = await _feed(
        dispatcher,
        bot,
        text="/stats",
        user_id=settings.admin_ids[0],
        chat_id=settings.maintenance_chat_id,
    )
    assert replies == ["<b>Yuko /stats</b>"]
    assert dispatcher["_stats"].rendered == 1


@pytest.mark.asyncio
async def test_live_mention_stats_from_admin_in_maintenance_replies(
    dispatcher: Dispatcher,
    bot: Bot,
    settings: ConfigLoader,
) -> None:
    replies = await _feed(
        dispatcher,
        bot,
        text="/stats@mvsyukobot",
        user_id=settings.admin_ids[0],
        chat_id=settings.maintenance_chat_id,
    )
    assert replies == ["<b>Yuko /stats</b>"]


@pytest.mark.asyncio
async def test_former_username_stats_hints_maintenance_admin(
    dispatcher: Dispatcher,
    bot: Bot,
    settings: ConfigLoader,
) -> None:
    replies = await _feed(
        dispatcher,
        bot,
        text="/stats@melvoice_bot",
        user_id=settings.admin_ids[0],
        chat_id=settings.maintenance_chat_id,
    )
    assert replies == [uk.STATS_WRONG_BOT.format(username="mvsyukobot")]
    assert dispatcher["_stats"].rendered == 0


@pytest.mark.asyncio
async def test_bare_stats_stays_gated(
    dispatcher: Dispatcher,
    bot: Bot,
    settings: ConfigLoader,
) -> None:
    stranger = await _feed(
        dispatcher,
        bot,
        text="/stats",
        user_id=999999,
        chat_id=settings.maintenance_chat_id,
    )
    cafe = await _feed(
        dispatcher,
        bot,
        text="/stats",
        user_id=settings.admin_ids[0],
        chat_id=-2004,
    )
    former_stranger = await _feed(
        dispatcher,
        bot,
        text="/stats@melvoice_bot",
        user_id=999999,
        chat_id=settings.maintenance_chat_id,
    )
    assert stranger == []
    assert cafe == []
    assert former_stranger == []
    assert dispatcher["_stats"].rendered == 0
