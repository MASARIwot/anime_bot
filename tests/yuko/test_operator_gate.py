"""Shared maintenance-chat gate for operator /stats and /docs."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from aiogram.types import Chat, User

from yuko.services.operator_gate import MaintenanceOperatorGate
from yuko.settings import ConfigLoader
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.admin import docs_command, stats_command


def test_maintenance_gate_requires_admin_and_maintenance_chat(settings: ConfigLoader) -> None:
    gate = MaintenanceOperatorGate(settings)
    admin = settings.admin_ids[0]
    cafe_chat_id = -2004
    dm_chat_id = admin

    assert gate.allowed(user_id=admin, chat_id=settings.maintenance_chat_id)
    assert not gate.allowed(user_id=admin, chat_id=settings.moderation_chat_id)
    assert not gate.allowed(user_id=admin, chat_id=cafe_chat_id)
    assert not gate.allowed(user_id=admin, chat_id=dm_chat_id)
    assert not gate.allowed(user_id=999999, chat_id=settings.maintenance_chat_id)


class _ReplyMessage:
    def __init__(self, *, user_id: int, chat_id: int, text: str) -> None:
        self.from_user = User(id=user_id, is_bot=False, first_name="Адмін", language_code="uk")
        self.chat = Chat(id=chat_id, type="supergroup", title="Staff")
        self.text = text
        self.replies: list[str] = []

    async def reply(self, text: str, **_kwargs) -> None:
        self.replies.append(text)


class _Stats:
    def __init__(self, gate: MaintenanceOperatorGate) -> None:
        self._gate = gate
        self.rendered = 0

    def allowed(self, *, user_id: int, chat_id: int) -> bool:
        return self._gate.allowed(user_id=user_id, chat_id=chat_id)

    async def render(self) -> str:
        self.rendered += 1
        return "<b>Yuko /stats</b>"


class _Docs:
    def __init__(self, gate: MaintenanceOperatorGate) -> None:
        self._gate = gate
        self.published = 0

    def allowed(self, *, user_id: int, chat_id: int) -> bool:
        return self._gate.allowed(user_id=user_id, chat_id=chat_id)

    async def publish(self, doc_id: str = "architecture"):
        self.published += 1
        return SimpleNamespace(url="https://telegra.ph/Yuko-architecture")


@pytest.mark.asyncio
async def test_stats_and_docs_reply_only_in_maintenance(settings: ConfigLoader) -> None:
    gate = MaintenanceOperatorGate(settings)
    bot = BotIdentity(id=99, username="yuko_bot")
    admin = settings.admin_ids[0]
    cafe_chat_id = -2004

    cases = (
        (settings.maintenance_chat_id, True),
        (settings.moderation_chat_id, False),
        (cafe_chat_id, False),
    )
    for chat_id, expect_reply in cases:
        stats = _Stats(gate)
        docs = _Docs(gate)
        stats_message = _ReplyMessage(user_id=admin, chat_id=chat_id, text="/stats")
        docs_message = _ReplyMessage(user_id=admin, chat_id=chat_id, text="/docs")

        await stats_command(stats_message, bot, stats)  # type: ignore[arg-type]
        await docs_command(docs_message, bot, docs)  # type: ignore[arg-type]

        if expect_reply:
            assert stats_message.replies == ["<b>Yuko /stats</b>"]
            assert docs_message.replies == ["https://telegra.ph/Yuko-architecture"]
            assert stats.rendered == 1
            assert docs.published == 1
        else:
            assert stats_message.replies == []
            assert docs_message.replies == []
            assert stats.rendered == 0
            assert docs.published == 0


@pytest.mark.asyncio
async def test_stats_and_docs_stay_silent_for_non_admin_in_maintenance(
    settings: ConfigLoader,
) -> None:
    gate = MaintenanceOperatorGate(settings)
    bot = BotIdentity(id=99, username="yuko_bot")
    stats = _Stats(gate)
    docs = _Docs(gate)
    stats_message = _ReplyMessage(
        user_id=999999,
        chat_id=settings.maintenance_chat_id,
        text="/stats@yuko_bot",
    )
    docs_message = _ReplyMessage(
        user_id=999999,
        chat_id=settings.maintenance_chat_id,
        text="/docs@yuko_bot",
    )

    await stats_command(stats_message, bot, stats)  # type: ignore[arg-type]
    await docs_command(docs_message, bot, docs)  # type: ignore[arg-type]

    assert stats_message.replies == []
    assert docs_message.replies == []
    assert stats.rendered == 0
    assert docs.published == 0


@pytest.mark.asyncio
async def test_stats_and_docs_accept_bot_mention_in_maintenance(settings: ConfigLoader) -> None:
    gate = MaintenanceOperatorGate(settings)
    bot = BotIdentity(id=99, username="yuko_bot")
    admin = settings.admin_ids[0]
    stats = _Stats(gate)
    docs = _Docs(gate)
    stats_message = _ReplyMessage(
        user_id=admin,
        chat_id=settings.maintenance_chat_id,
        text="/stats@yuko_bot",
    )
    docs_message = _ReplyMessage(
        user_id=admin,
        chat_id=settings.maintenance_chat_id,
        text="/docs@yuko_bot",
    )

    await stats_command(stats_message, bot, stats)  # type: ignore[arg-type]
    await docs_command(docs_message, bot, docs)  # type: ignore[arg-type]

    assert stats_message.replies == ["<b>Yuko /stats</b>"]
    assert docs_message.replies == ["https://telegra.ph/Yuko-architecture"]
