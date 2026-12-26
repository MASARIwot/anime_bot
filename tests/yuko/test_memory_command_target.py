"""Group /memory still replies for this bot; a former @username is ignored."""

from __future__ import annotations

from datetime import datetime

import pytest
from aiogram.types import Chat, Message, User

from yuko.domain.view import Screen
from yuko.i18n import uk
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.commands import cmd_memory


class _ReplyMessage:
    def __init__(self, *, text: str, chat_type: str = "private") -> None:
        self.from_user = User(id=7, is_bot=False, first_name="Оля", language_code="uk")
        self.chat = Chat(id=7 if chat_type == "private" else -5531362427, type=chat_type, title="Yuko Test Maintenance")
        self.text = text
        self.answers: list[str] = []
        self.bot = None
        self.is_topic_message = False
        self.message_thread_id = None
        self.message_id = 10

    async def answer(self, text: str, **_kwargs):
        self.answers.append(text)
        return Message(
            message_id=42,
            date=datetime(2026, 12, 26, 12, 0, 0),
            chat=self.chat,
            text=text,
        )


class _Commands:
    async def language_for(self, *_args, **_kwargs) -> str:
        return "uk"


class _Memory:
    def __init__(self) -> None:
        self.opened = 0
        self.relocated: list[tuple[str, int]] = []

    async def memory_screen(self, **_kwargs) -> Screen:
        self.opened += 1
        return Screen(text="Пам'ять у цьому чаті: матча")

    def group_memory_notice(self, language: str) -> Screen:
        assert language == "uk"
        return Screen(
            text=uk.MEMORY_LIST_GROUP_NOTICE,
            html=False,
            deep_link_payload="memory",
            deep_link_label=uk.MEMORY_OPEN_DM,
        )

    async def pending_confirmation_screens(self, *_args, **_kwargs):
        return []

    async def screen_binding(self, screen):
        return (-5531362427, 0)

    async def relocate_screen(self, screen, chat_id, thread_id=0) -> None:
        self.relocated.append((screen.text, chat_id))


class _Bot:
    def __init__(self, *, dm_ok: bool = True) -> None:
        self.dm_ok = dm_ok
        self.dms: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **_kwargs):
        if not self.dm_ok:
            raise RuntimeError("bot can't initiate conversation")
        self.dms.append((chat_id, text))
        return Message(
            message_id=77,
            date=datetime(2026, 12, 26, 12, 0, 0),
            chat=Chat(id=chat_id, type="private", first_name="Оля"),
            text=text,
        )


@pytest.mark.asyncio
async def test_memory_bare_and_live_mention_reply() -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    for text in ("/memory", "/memory@mvsyukobot"):
        memory = _Memory()
        message = _ReplyMessage(text=text)
        await cmd_memory(message, _Commands(), bot, None, memory, None)  # type: ignore[arg-type]
        assert memory.opened == 1
        assert message.answers == ["Пам'ять у цьому чаті: матча"]


@pytest.mark.asyncio
async def test_private_memory_shows_queued_ukrainian_confirmation() -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    memory = _Memory()

    async def pending(*_args, **_kwargs):
        return [Screen(text="Зберегти це?\nhealth_note: алергія")]

    memory.pending_confirmation_screens = pending  # type: ignore[method-assign]
    message = _ReplyMessage(text="/memory")

    async def answer(text: str, **_kwargs):
        if text.startswith("Зберегти це?"):
            assert memory.relocated == [("Зберегти це?\nhealth_note: алергія", 7)]
        message.answers.append(text)
        return Message(
            message_id=42,
            date=datetime(2026, 12, 26, 12, 0, 0),
            chat=message.chat,
            text=text,
        )

    message.answer = answer  # type: ignore[method-assign]
    await cmd_memory(message, _Commands(), bot, None, memory, None)  # type: ignore[arg-type]
    assert message.answers[0] == "Зберегти це?\nhealth_note: алергія"
    assert message.answers[1] == "Пам'ять у цьому чаті: матча"
    assert memory.relocated == [("Зберегти це?\nhealth_note: алергія", 7)]


@pytest.mark.asyncio
async def test_failed_private_memory_send_does_not_relocate_pending_prompt() -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    memory = _Memory()

    async def pending(*_args, **_kwargs):
        return [Screen(text="Зберегти це?\nhealth_note: алергія")]

    memory.pending_confirmation_screens = pending  # type: ignore[method-assign]
    message = _ReplyMessage(text="/memory")

    async def fail_answer(text: str, **_kwargs):
        return None

    message.answer = fail_answer  # type: ignore[method-assign]
    await cmd_memory(message, _Commands(), bot, None, memory, None)  # type: ignore[arg-type]
    assert memory.relocated == [
        ("Зберегти це?\nhealth_note: алергія", 7),
        ("Зберегти це?\nhealth_note: алергія", -5531362427),
    ]


@pytest.mark.asyncio
async def test_memory_aimed_at_former_username_stays_silent() -> None:
    bot = BotIdentity(id=99, username="mvsyukobot")
    memory = _Memory()
    message = _ReplyMessage(text="/memory@melvoice_bot", chat_type="supergroup")
    await cmd_memory(message, _Commands(), bot, None, memory, None)  # type: ignore[arg-type]
    assert memory.opened == 0
    assert message.answers == []


@pytest.mark.asyncio
async def test_group_memory_falls_back_to_dm_without_public_facts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    identity = BotIdentity(id=99, username="mvsyukobot")
    memory = _Memory()
    telegram = _Bot()
    message = _ReplyMessage(text="/memory", chat_type="supergroup")

    async def no_ephemeral(*_args, **_kwargs):
        return None

    monkeypatch.setattr("yuko.telegram.handlers.commands.try_ephemeral", no_ephemeral)

    await cmd_memory(message, _Commands(), identity, telegram, memory, None)  # type: ignore[arg-type]
    assert memory.opened == 1
    assert telegram.dms == [(7, "Пам'ять у цьому чаті: матча")]
    assert message.answers == []
    assert uk.MEMORY_GROUP_NOTICE not in "".join(message.answers)
    assert memory.relocated == [("Пам'ять у цьому чаті: матча", 7)]


@pytest.mark.asyncio
async def test_group_memory_lists_in_dm_notice_not_confirmation_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    identity = BotIdentity(id=99, username="mvsyukobot")
    memory = _Memory()
    telegram = _Bot(dm_ok=False)
    message = _ReplyMessage(text="/memory", chat_type="supergroup")

    async def no_ephemeral(*_args, **_kwargs):
        return None

    monkeypatch.setattr("yuko.telegram.handlers.commands.try_ephemeral", no_ephemeral)

    await cmd_memory(message, _Commands(), identity, telegram, memory, None)  # type: ignore[arg-type]
    assert memory.opened == 1
    assert telegram.dms == []
    assert message.answers == [uk.MEMORY_LIST_GROUP_NOTICE]
    assert uk.MEMORY_GROUP_NOTICE not in message.answers
    assert "матча" not in message.answers[0]
    assert memory.relocated == [
        ("Пам'ять у цьому чаті: матча", 7),
        ("Пам'ять у цьому чаті: матча", -5531362427),
    ]
