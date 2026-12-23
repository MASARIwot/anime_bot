"""Shared work list: service rules, /todo commands, and named phrases."""

from __future__ import annotations

from datetime import datetime

import pytest
from aiogram.filters import CommandObject
from aiogram.types import Chat, Message, User

from tests.yuko.helpers import build_turns, turn
from yuko.domain.work import (
    can_edit,
    can_view,
    default_visibility,
    dependency_cycle,
    parse_todo_command,
    parse_work_phrase,
)
from yuko.repositories.chats import PostgresChatRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.repositories.work_items import PostgresWorkItemRepository
from yuko.services.commands import CommandService
from yuko.services.privacy import PrivacyService
from yuko.services.work import WorkContext, WorkService
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.commands import cmd_todo


def _service(sessions) -> WorkService:
    return WorkService(
        PostgresWorkItemRepository(sessions),
        PostgresUserRepository(sessions),
        PostgresChatRepository(sessions),
    )


def _ctx(**overrides) -> WorkContext:
    base = dict(
        user_id=7,
        chat_id=-100,
        thread_id=0,
        chat_type="supergroup",
        language="uk",
    )
    base.update(overrides)
    return WorkContext(**base)


async def _seed(sessions) -> None:
    users = PostgresUserRepository(sessions)
    chats = PostgresChatRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", username="olha")
    await users.upsert(user_id=8, first_name="Іра", username="ira")
    await users.upsert(user_id=9, first_name="Петро", username="petro")
    await chats.upsert(chat_id=-100, chat_type="supergroup", title="Кафе")
    await chats.upsert(chat_id=-200, chat_type="supergroup", title="Інша")
    await chats.touch_member(-100, 7)
    await chats.touch_member(-100, 8)
    await chats.touch_member(-100, 9)
    await chats.touch_member(-200, 7)


def test_group_default_is_shared_and_todo_parser_covers_commands() -> None:
    assert default_visibility("supergroup") == "chat"
    assert default_visibility("private") == "private"
    assert parse_todo_command("").action == "list"
    assert parse_todo_command("add Замовити молоко").title == "Замовити молоко"
    doing = parse_todo_command("3 doing")
    assert doing.action == "status" and doing.status == "doing" and doing.item_id == 3
    blocked = parse_todo_command("3 block чекаємо постачальника")
    assert blocked.action == "block" and blocked.note == "чекаємо постачальника"
    assigned = parse_todo_command("3 assign @ira")
    assert assigned.action == "assign" and assigned.assignee_token == "@ira"
    depends = parse_todo_command("4 depends 3")
    assert depends.action == "depend" and depends.depends_on_id == 3
    assert parse_todo_command("3 done").action == "close"
    assert parse_todo_command("3 cancel").action == "cancel"
    assert parse_todo_command("done").action == "list_done"


def test_named_phrases_match_and_ordinary_chat_does_not() -> None:
    created = parse_work_phrase("Юко, додай справу: замовити молоко")
    assert created is not None and created.action == "create"
    assert created.title == "замовити молоко"
    listed = parse_work_phrase("Юко, список справ")
    assert listed is not None and listed.action == "list"
    closed = parse_work_phrase("Юко, справа 3 готова")
    assert closed is not None and closed.action == "close" and closed.item_id == 3
    blocked = parse_work_phrase("Юко, справа 3: чекаємо постачальника")
    assert blocked is not None and blocked.action == "block"
    depends = parse_work_phrase("Юко, справа 4 залежить від 3")
    assert depends is not None and depends.depends_on_id == 3
    assert parse_work_phrase("сьогодні треба купити молоко") is None
    assert parse_work_phrase("меню геншин") is None


def test_cycle_check_and_edit_rules() -> None:
    assert dependency_cycle(1, 1, {1: None})
    assert dependency_cycle(1, 2, {1: None, 2: 1})
    assert not dependency_cycle(2, 1, {1: None, 2: None})
    from yuko.domain.work import WorkItem

    now = datetime(2026, 12, 23)
    shared = WorkItem(
        id=1,
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="chat",
        title="столи",
        status="open",
        assignee_user_id=8,
        progress_note=None,
        blocker_note=None,
        depends_on_id=None,
        created_at=now,
        updated_at=now,
        closed_at=None,
    )
    private = WorkItem(
        id=2,
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="private",
        title="секрет",
        status="open",
        assignee_user_id=7,
        progress_note=None,
        blocker_note=None,
        depends_on_id=None,
        created_at=now,
        updated_at=now,
        closed_at=None,
    )
    assert can_view(shared, 9)
    assert can_edit(shared, 7) and can_edit(shared, 8)
    assert not can_edit(shared, 9)
    assert can_view(private, 7)
    assert not can_view(private, 9)


@pytest.mark.asyncio
async def test_group_list_is_shared_and_shows_assignee(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    created = await work.handle_command("add Підготувати столи", _ctx())
    assert "Підготувати столи" in created.text
    assert "відкрита" in created.text
    listed = await work.handle_command("", _ctx(user_id=8))
    assert "Список справ" in listed.text
    assert "Підготувати столи" in listed.text
    assert "Оля" in listed.text
    items = await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0)
    assert items[0].visibility == "chat"
    assert items[0].assignee_user_id == 7


@pytest.mark.asyncio
async def test_only_creator_and_assignee_can_edit(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    await work.handle_command("add Меню", _ctx())
    item_id = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0))[0].id
    denied = await work.handle_command(f"{item_id} doing", _ctx(user_id=9))
    assert "лише автор і виконавець" in denied.text
    allowed = await work.handle_command(f"{item_id} doing", _ctx(user_id=7))
    assert "в роботі" in allowed.text
    assigned = await work.handle_command(f"{item_id} assign @ira", _ctx(user_id=7))
    assert "Іра" in assigned.text
    by_assignee = await work.handle_command(f"{item_id} progress меню набрано", _ctx(user_id=8))
    assert "меню набрано" in by_assignee.text


@pytest.mark.asyncio
async def test_private_title_does_not_leak_on_the_shared_list(sessions) -> None:
    await _seed(sessions)
    repo = PostgresWorkItemRepository(sessions)
    secret = await repo.create(
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="private",
        title="таємна справа Олі",
        assignee_user_id=7,
    )
    await repo.create(
        chat_id=-100,
        thread_id=0,
        created_by=8,
        visibility="chat",
        title="спільні столи",
        assignee_user_id=8,
    )
    work = _service(sessions)
    listed = await work.handle_command("", _ctx(user_id=8))
    assert "спільні столи" in listed.text
    assert "таємна справа Олі" not in listed.text
    hidden = await work.handle_command(str(secret.id), _ctx(user_id=8))
    assert "таємна справа Олі" not in hidden.text
    assert "немає" in hidden.text
    owner = await work.handle_command(str(secret.id), _ctx(user_id=7))
    assert "таємна справа Олі" in owner.text


@pytest.mark.asyncio
async def test_cycle_is_refused_and_close_warns_dependents(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    repo = PostgresWorkItemRepository(sessions)
    await work.handle_command("add Молоко", _ctx())
    await work.handle_command("add Меню", _ctx())
    first, second = await repo.list_in_thread(-100, 0)
    linked = await work.handle_command(f"{second.id} depends {first.id}", _ctx())
    assert f"#{second.id}" in linked.text and f"#{first.id}" in linked.text
    loop = await work.handle_command(f"{first.id} depends {second.id}", _ctx())
    assert "зациклиться" in loop.text
    closed = await work.handle_command(f"{first.id} done", _ctx())
    assert "закрито" in closed.text
    assert f"#{second.id}" in closed.text
    still = await repo.get(second.id)
    assert still is not None
    assert still.depends_on_id == first.id
    assert still.status == "open"


@pytest.mark.asyncio
async def test_block_cancel_and_other_chat_stay_apart(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    await work.handle_command("add Постачання", _ctx())
    item_id = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0))[0].id
    blocked = await work.handle_command(f"{item_id} block чекаємо постачальника", _ctx())
    assert "заблокована" in blocked.text
    assert "чекаємо постачальника" in blocked.text
    other = await work.handle_command("", _ctx(chat_id=-200))
    assert "Постачання" not in other.text
    cancelled = await work.handle_command(f"{item_id} cancel", _ctx())
    assert "скасовано" in cancelled.text
    opened = await work.handle_command("", _ctx())
    assert "Постачання" not in opened.text
    done_list = await work.handle_command("done", _ctx())
    assert "Постачання" in done_list.text


@pytest.mark.asyncio
async def test_named_phrase_creates_on_the_turn_path(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    turns, _reply, _intent, _vibe = await build_turns(sessions, work=work)
    result = await turns.handle(turn(text="Юко, додай справу: замовити молоко"))
    assert result.kind == "reply"
    assert "замовити молоко" in result.messages[0].text
    silent = await turns.handle(turn(text="список справ", telegram_message_id=11))
    assert silent.kind == "silence"
    listed = await turns.handle(turn(text="Юко, список справ", telegram_message_id=12))
    assert listed.kind == "reply"
    assert "замовити молоко" in listed.messages[0].text


@pytest.mark.asyncio
async def test_todo_command_handler_lists_the_shared_group_board(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    await work.handle_command("add Серветки", _ctx())
    sent: list[str] = []

    async def answer(text, **kwargs):
        sent.append(text)
        return Message(
            message_id=99,
            date=datetime(2026, 12, 23, 12, 0, 0),
            chat=Chat(id=-100, type="supergroup", title="Кафе"),
            from_user=User(id=99, is_bot=True, first_name="Юко"),
            text=text,
        )

    message = Message(
        message_id=10,
        date=datetime(2026, 12, 23, 12, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Кафе"),
        from_user=User(id=8, is_bot=False, first_name="Іра", language_code="uk"),
        text="/todo",
    )
    object.__setattr__(message, "answer", answer)
    commands = CommandService(
        users=PostgresUserRepository(sessions),
        privacy=PrivacyService(PostgresUserRepository(sessions)),
        menu=None,  # type: ignore[arg-type]
        ops=None,  # type: ignore[arg-type]
        moderation=None,  # type: ignore[arg-type]
    )
    await cmd_todo(
        message,
        CommandObject(prefix="/", command="todo", args=None),
        commands,
        BotIdentity(id=99, username="yuko_bot"),
        work,
    )
    assert sent
    assert "Серветки" in sent[0]
    assert "Оля" in sent[0]


@pytest.mark.asyncio
async def test_english_catalog_lists_the_work_list(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    created = await work.handle_command("add Buy milk", _ctx(language="en"))
    assert "Buy milk" in created.text
    listed = await work.handle_command("", _ctx(language="en", user_id=8))
    assert "Work list" in listed.text
    assert "Buy milk" in listed.text
