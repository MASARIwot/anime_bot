"""Group /memory still replies for this bot; a former @username is ignored."""

from __future__ import annotations

import pytest
from aiogram.types import Chat, User

from yuko.domain.view import Screen
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.commands import cmd_memory


class _ReplyMessage:
    def __init__(self, *, text: str, chat_type: str = "private") -> None:
        self.from_user = User(id=7, is_bot=False, first_name="Оля", language_code="uk")
        self.chat = Chat(id=7 if chat_type == "private" else -5531362427, type=chat_type, title="Yuko Test Maintenance")
        self.text = text
        self.answers: list[str] = []
        self.bot = None

    async def answer(self, text: str, **_kwargs):
        self.answers.append(text)
        return self


class _Commands:
    async def language_for(self, *_args, **_kwargs) -> str:
        return "uk"


class _Memory:
    def __init__(self) -> None:
        self.opened = 0

    async def memory_screen(self, **_kwargs) -> Screen:
        self.opened += 1
        return Screen(text="Пам'ять у цьому чаті")


@pytest.mark.asyncio
async def test_memory_bare_and_live_mention_reply() -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    for text in ("/memory", "/memory@mvsyukobot"):
        memory = _Memory()
        message = _ReplyMessage(text=text)
        await cmd_memory(message, _Commands(), bot, None, memory, None)  # type: ignore[arg-type]
        assert memory.opened == 1
        assert message.answers == ["Пам'ять у цьому чаті"]


@pytest.mark.asyncio
async def test_memory_aimed_at_former_username_stays_silent() -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    memory = _Memory()
    message = _ReplyMessage(text="/memory@melvoice_bot", chat_type="supergroup")
    await cmd_memory(message, _Commands(), bot, None, memory, None)  # type: ignore[arg-type]
    assert memory.opened == 0
    assert message.answers == []
