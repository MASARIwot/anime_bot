"""Shared work list: service rules, /todo commands, and named phrases."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from aiogram.filters import CommandObject
from aiogram.types import Chat, Message, User

from tests.yuko.helpers import build_turns, turn
from yuko.domain.work import (
    DueMoment,
    can_edit,
    can_view,
    default_visibility,
    dependency_cycle,
    due_is_overdue,
    parse_due_text,
    parse_todo_command,
    parse_work_phrase,
    parse_work_plan,
    parse_work_progress_update,
)
from yuko.repositories.chats import PostgresChatRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.repositories.work_items import PostgresWorkItemRepository
from yuko.services.commands import CommandService
from yuko.services.privacy import PrivacyService
from yuko.services.work import WorkContext, WorkService
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.commands import cmd_todo


KYIV = ZoneInfo("Europe/Kyiv")
FROZEN_NOW = datetime(2026, 12, 26, 12, 0, tzinfo=KYIV)


def _service(sessions, clock=None) -> WorkService:
    return WorkService(
        PostgresWorkItemRepository(sessions),
        PostgresUserRepository(sessions),
        PostgresChatRepository(sessions),
        clock=clock,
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
    due = parse_todo_command("3 due завтра")
    assert due.action == "due" and due.item_id == 3 and due.due_text == "завтра"
    timed = parse_todo_command("3 due 27.12 18:00")
    assert timed.action == "due" and timed.due_text == "27.12 18:00"
    cleared = parse_todo_command("3 due none")
    assert cleared.action == "due" and cleared.clear_due
    empty = parse_todo_command("3 due")
    assert empty.action == "due" and empty.due_text == ""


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
    due = parse_work_phrase("Юко, справа 3 до завтра")
    assert due is not None and due.action == "due" and due.due_text == "завтра"
    timed = parse_work_phrase("Юко, справа 3 до 27.12 18:00")
    assert timed is not None and timed.due_text == "27.12 18:00"
    cleared = parse_work_phrase("Юко, справа 3 без дати")
    assert cleared is not None and cleared.clear_due
    english = parse_work_phrase("Yuko, todo 3 due tomorrow")
    assert english is not None and english.action == "due" and english.due_text == "tomorrow"
    assert parse_work_phrase("сьогодні треба купити молоко") is None
    assert parse_work_phrase("меню геншин") is None


def test_due_parser_covers_date_only_datetime_and_clear() -> None:
    today = parse_due_text("сьогодні", FROZEN_NOW)
    assert isinstance(today, DueMoment) and not today.has_time
    assert today.at.astimezone(KYIV).date().isoformat() == "2026-12-26"
    tomorrow = parse_due_text("завтра", FROZEN_NOW)
    assert isinstance(tomorrow, DueMoment) and not tomorrow.has_time
    assert tomorrow.at.astimezone(KYIV).date().isoformat() == "2026-12-27"
    friday = parse_due_text("пʼятниця", FROZEN_NOW)
    assert isinstance(friday, DueMoment)
    assert friday.at.astimezone(KYIV).date().isoformat() == "2027-01-01"
    dated = parse_due_text("27.12", FROZEN_NOW)
    assert isinstance(dated, DueMoment) and not dated.has_time
    timed = parse_due_text("27.12 18:00", FROZEN_NOW)
    assert isinstance(timed, DueMoment) and timed.has_time
    local = timed.at.astimezone(KYIV)
    assert local.hour == 18 and local.minute == 0
    january = parse_due_text("05.01", FROZEN_NOW)
    assert isinstance(january, DueMoment) and not january.has_time
    assert january.at.astimezone(KYIV).date().isoformat() == "2027-01-05"
    january_timed = parse_due_text("05.01 09:30", FROZEN_NOW)
    assert isinstance(january_timed, DueMoment) and january_timed.has_time
    assert january_timed.at.astimezone(KYIV).isoformat().startswith("2027-01-05T09:30")
    explicit_past = parse_due_text("05.01.2026", FROZEN_NOW)
    assert isinstance(explicit_past, DueMoment)
    assert explicit_past.at.astimezone(KYIV).date().isoformat() == "2026-01-05"
    same_day_past_time = parse_due_text("26.12 11:00", FROZEN_NOW)
    assert isinstance(same_day_past_time, DueMoment)
    assert same_day_past_time.at.astimezone(KYIV).date().isoformat() == "2026-12-26"
    leap = parse_due_text("29.02", FROZEN_NOW)
    assert isinstance(leap, DueMoment) and not leap.has_time
    assert leap.at.astimezone(KYIV).date().isoformat() == "2028-02-29"
    after_leap = parse_due_text("29.02", datetime(2028, 3, 1, 12, 0, tzinfo=KYIV))
    assert isinstance(after_leap, DueMoment)
    assert after_leap.at.astimezone(KYIV).date().isoformat() == "2032-02-29"
    assert parse_due_text("29.02.2026", FROZEN_NOW) is None
    assert parse_due_text("none", FROZEN_NOW) == "clear"
    assert parse_due_text("без дати", FROZEN_NOW) == "clear"
    assert parse_due_text("коли вийде", FROZEN_NOW) is None
    assert parse_due_text("32.12", FROZEN_NOW) is None


def test_overdue_uses_kyiv_day_or_clock() -> None:
    from yuko.domain.work import WorkItem

    created = datetime(2026, 12, 20, tzinfo=timezone.utc)
    date_only = WorkItem(
        id=1,
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="chat",
        title="молоко",
        status="open",
        assignee_user_id=7,
        progress_note=None,
        blocker_note=None,
        depends_on_id=None,
        created_at=created,
        updated_at=created,
        closed_at=None,
        due_at=datetime(2026, 12, 26, 0, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=False,
    )
    timed = WorkItem(
        id=2,
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="chat",
        title="меню",
        status="doing",
        assignee_user_id=7,
        progress_note=None,
        blocker_note=None,
        depends_on_id=None,
        created_at=created,
        updated_at=created,
        closed_at=None,
        due_at=datetime(2026, 12, 26, 11, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=True,
    )
    closed = WorkItem(
        id=3,
        chat_id=-100,
        thread_id=0,
        created_by=7,
        visibility="chat",
        title="старе",
        status="done",
        assignee_user_id=7,
        progress_note=None,
        blocker_note=None,
        depends_on_id=None,
        created_at=created,
        updated_at=created,
        closed_at=created,
        due_at=datetime(2026, 12, 20, 0, 0, tzinfo=KYIV).astimezone(timezone.utc),
        due_has_time=False,
    )
    noon = datetime(2026, 12, 26, 12, 0, tzinfo=KYIV)
    next_morning = datetime(2026, 12, 27, 0, 1, tzinfo=KYIV)
    assert not due_is_overdue(date_only, noon)
    assert due_is_overdue(date_only, next_morning)
    assert due_is_overdue(timed, noon)
    assert not due_is_overdue(closed, next_morning)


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


@pytest.mark.asyncio
async def test_due_date_shows_on_list_and_detail(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions, clock=lambda: FROZEN_NOW)
    await work.handle_command("add Молоко", _ctx())
    item_id = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0))[0].id
    dated = await work.handle_command(f"{item_id} due завтра", _ctx())
    assert "Термін: 27.12." in dated.text
    assert "прострочено" not in dated.text
    listed = await work.handle_command("", _ctx(user_id=8))
    assert "до 27.12" in listed.text
    timed = await work.handle_command(f"{item_id} due 27.12 18:00", _ctx())
    assert "Термін: 27.12 18:00." in timed.text
    stored = await PostgresWorkItemRepository(sessions).get(item_id)
    assert stored is not None
    assert stored.due_has_time
    assert stored.due_at is not None


@pytest.mark.asyncio
async def test_overdue_open_item_is_marked_and_closed_keeps_the_date(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions, clock=lambda: FROZEN_NOW)
    repo = PostgresWorkItemRepository(sessions)
    await work.handle_command("add Молоко", _ctx())
    item_id = (await repo.list_in_thread(-100, 0))[0].id
    await work.handle_command(f"{item_id} due 25.12.2026", _ctx())
    listed = await work.handle_command("", _ctx())
    assert "прострочено" in listed.text
    shown = await work.handle_command(str(item_id), _ctx())
    assert "прострочено" in shown.text
    closed = await work.handle_command(f"{item_id} done", _ctx())
    assert "Термін: 25.12." in closed.text
    assert "прострочено" not in closed.text
    kept = await repo.get(item_id)
    assert kept is not None and kept.due_at is not None
    done_list = await work.handle_command("done", _ctx())
    assert "до 25.12" in done_list.text
    assert "прострочено" not in done_list.text


@pytest.mark.asyncio
async def test_only_creator_and_assignee_can_set_or_clear_due(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions, clock=lambda: FROZEN_NOW)
    await work.handle_command("add Меню", _ctx())
    item_id = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0))[0].id
    denied = await work.handle_command(f"{item_id} due завтра", _ctx(user_id=9))
    assert "лише автор і виконавець" in denied.text
    allowed = await work.handle_command(f"{item_id} due завтра", _ctx(user_id=7))
    assert "27.12" in allowed.text
    await work.handle_command(f"{item_id} assign @ira", _ctx(user_id=7))
    by_assignee = await work.handle_command(f"{item_id} due 28.12 09:30", _ctx(user_id=8))
    assert "28.12 09:30" in by_assignee.text
    cleared = await work.handle_command(f"{item_id} due none", _ctx(user_id=8))
    assert "Термін:" not in cleared.text
    stored = await PostgresWorkItemRepository(sessions).get(item_id)
    assert stored is not None
    assert stored.due_at is None
    unclear = await work.handle_command(f"{item_id} due коли вийде", _ctx(user_id=7))
    assert "Не зрозуміла дату" in unclear.text


@pytest.mark.asyncio
async def test_named_phrase_sets_due_date(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions, clock=lambda: FROZEN_NOW)
    turns, _reply, _intent, _vibe = await build_turns(sessions, work=work)
    created = await turns.handle(turn(text="Юко, додай справу: замовити молоко"))
    assert created.kind == "reply"
    item_id = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0))[0].id
    due = await turns.handle(turn(text=f"Юко, справа {item_id} до завтра", telegram_message_id=21))
    assert due.kind == "reply"
    assert "27.12" in due.messages[0].text
    listed = await turns.handle(turn(text="Юко, список справ", telegram_message_id=22))
    assert "до 27.12" in listed.messages[0].text


PLAN = (
    "Юко, серіал треба озвучити. Переклад наполовину зробила Оля. "
    "Потім озвучка — Іра і Петро. Потім публікація — Марія."
)


async def _seed_plan_people(sessions) -> None:
    await _seed(sessions)
    users = PostgresUserRepository(sessions)
    chats = PostgresChatRepository(sessions)
    await users.upsert(user_id=10, first_name="Марія", username="maria")
    await chats.touch_member(-100, 10)


def test_plan_list_and_progress_phrases_match() -> None:
    plan = parse_work_plan(PLAN)
    assert plan is not None
    assert [item.title for item in plan.items] == ["Переклад", "Озвучка", "Публікація"]
    assert plan.items[0].assignee_tokens == ("Оля",)
    assert plan.items[0].status == "doing"
    assert plan.items[1].assignee_tokens == ("Іра", "Петро")
    listed = parse_work_phrase("Юко, список задач")
    assert listed is not None and listed.action == "list"
    progress = parse_work_phrase("Юко, покажи список і прогрес")
    assert progress is not None and progress.action == "list"
    empty_ask = parse_work_phrase("Юко, чому список порожній")
    assert empty_ask is not None and empty_ask.action == "list"
    finished = parse_work_progress_update("Юко, Оля закінчила переклад")
    assert finished is not None and finished.status == "done"
    after_verb = parse_work_progress_update("Юко, переклад закінчила Оля")
    assert after_verb is not None and after_verb.assignee_tokens == ("Оля",)
    joint = parse_work_progress_update("Юко, Іра і Петро закінчили озвучку")
    assert joint is not None and joint.assignee_tokens == ("Іра", "Петро")
    comma_joint = parse_work_progress_update("Юко, Іра, Петро закінчили озвучку")
    assert comma_joint is not None and comma_joint.assignee_tokens == ("Іра", "Петро")
    oxford = parse_work_progress_update("Yuko, Ira, and Petro finished dubbing")
    assert oxford is not None and oxford.assignee_tokens == ("Ira", "Petro")
    paused = parse_work_progress_update("Добре, Оля закінчила переклад")
    assert paused is not None and paused.assignee_tokens == ("Оля",)
    paused_joint = parse_work_progress_update("Ок, Іра, Петро закінчили озвучку")
    assert paused_joint is not None and paused_joint.assignee_tokens == ("Іра", "Петро")
    named_before = parse_work_plan("Юко, Оля зробила переклад. Потім озвучка — Іра.")
    assert named_before is not None
    assert named_before.items[0].assignee_tokens == ("Оля",)
    comma_plan = parse_work_plan("Юко, переклад зробила Оля. Потім Іра, Петро взяли озвучку.")
    assert comma_plan is not None
    assert comma_plan.items[1].assignee_tokens == ("Іра", "Петро")
    addressed = parse_work_plan("Марія, переклад зробила Оля. Потім озвучка — Іра.")
    assert addressed is not None
    assert addressed.items[0].assignee_tokens == ("Оля",)
    opener = parse_work_plan("Слухай, переклад зробила Оля. Потім озвучка — Іра.")
    assert opener is not None
    assert opener.items[0].assignee_tokens == ("Оля",)
    started = parse_work_plan("Юко, спочатку переклад зробила Оля. Потім озвучка — Іра.")
    assert started is not None
    assert started.items[0].assignee_tokens == ("Оля",)
    assert started.items[1].assignee_tokens == ("Іра",)
    described = parse_work_plan("Юко, швидкий переклад зробила Оля. Потім озвучка — Іра.")
    assert described is not None
    assert described.items[0].assignee_tokens == ("Оля",)
    mentioned = parse_work_plan("Юко, переклад зробив @olha. Потім озвучка — Іра.")
    assert mentioned is not None
    assert mentioned.items[0].assignee_tokens == ("@olha",)
    handle_stop = parse_work_plan("Юко, переклад зробив @okay. Потім озвучка — Іра.")
    assert handle_stop is not None
    assert handle_stop.items[0].assignee_tokens == ("@okay",)
    paused_subject = parse_work_progress_update("Оля, переклад закінчила")
    assert paused_subject is not None and paused_subject.assignee_tokens == ("Оля",)
    handle_done = parse_work_progress_update("Юко, переклад закінчив @you")
    assert handle_done is not None and handle_done.assignee_tokens == ("@you",)
    comma_step = parse_work_plan("Юко, озвучка, Іра і Петро. Потім публікація — Марія.")
    assert comma_step is not None
    assert comma_step.items[0].assignee_tokens == ("Іра", "Петро")
    assert comma_step.items[1].assignee_tokens == ("Марія",)
    verb_last = parse_work_plan("Юко, Оля переклад зробила. Потім озвучка — Іра.")
    assert verb_last is not None
    assert verb_last.items[0].assignee_tokens == ("Оля",)
    comma_verb = parse_work_plan("Оля, переклад зробила. Потім озвучка — Іра.")
    assert comma_verb is not None
    assert comma_verb.items[0].assignee_tokens == ("Оля",)
    assert parse_work_progress_update("Юко, Оля закінчила переклад @ira") is None
    finished_by = parse_work_plan("Yuko, translation finished by Olha. Then dubbing by Ira.")
    assert finished_by is not None
    assert finished_by.items[0].assignee_tokens == ("Olha",)
    started_done = parse_work_progress_update("Юко, спочатку Оля закінчила переклад")
    assert started_done is not None and started_done.assignee_tokens == ("Оля",)
    by_done = parse_work_progress_update("Yuko, translation finished by Olha")
    assert by_done is not None and by_done.assignee_tokens == ("Olha",)
    assert parse_work_plan("Юко, переклади це. Потім опублікуй.") is None
    assert parse_work_plan("Yuko, translate this. Then publish it.") is None
    assert parse_work_plan("Yuko, a dubious claim. Then publish the note.") is None
    english = parse_work_plan(
        "Yuko, the series needs dubbing. Translation is half done by Olha. "
        "Then dubbing by Ira and Petro. Then publishing by Maria."
    )
    assert english is not None
    assert english.items[0].assignee_tokens == ("Olha",)
    assert parse_work_phrase("сьогодні треба купити молоко") is None
    assert parse_work_plan("сьогодні треба купити молоко") is None
    from yuko.i18n import en, uk

    assert "Список задач" in uk.HELP_GROUP
    assert "Task list" in en.HELP_GROUP


@pytest.mark.asyncio
async def test_group_plan_becomes_shared_items_and_updates_change_them(sessions) -> None:
    await _seed_plan_people(sessions)
    work = _service(sessions)
    turns, reply, _intent, _vibe = await build_turns(sessions, work=work)
    planned = await turns.handle(turn(text=PLAN))
    assert planned.kind == "reply"
    text = planned.messages[0].text
    assert "Список справ" in text
    assert "Переклад" in text and "Оля" in text and "наполовину" in text
    assert text.count("Озвучка") == 2
    assert "Іра" in text and "Петро" in text
    assert "Публікація" in text and "Марія" in text
    assert "готова" not in text
    items = await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0)
    assert len(items) == 4
    assert all(item.visibility == "chat" for item in items)
    translation = next(item for item in items if item.title == "Переклад")
    assert translation.status == "doing"
    assert translation.assignee_user_id == 7
    dubbing = [item for item in items if item.title == "Озвучка"]
    assert {item.assignee_user_id for item in dubbing} == {8, 9}

    translated = await turns.handle(
        turn(text="Юко, Оля закінчила переклад", telegram_message_id=31)
    )
    assert translated.kind == "reply"
    assert "Переклад" not in translated.messages[0].text
    assert "Озвучка" in translated.messages[0].text
    stored = await PostgresWorkItemRepository(sessions).get(translation.id)
    assert stored is not None and stored.status == "done"

    one_dubber = await turns.handle(
        turn(text="Юко, Іра закінчила озвучку", telegram_message_id=32)
    )
    assert one_dubber.kind == "reply"
    remaining = one_dubber.messages[0].text
    assert remaining.count("Озвучка") == 1
    assert "Петро" in remaining
    assert "Іра" not in remaining
    assert "Публікація" in remaining and "Марія" in remaining

    listed = await turns.handle(turn(text="Юко, список задач", telegram_message_id=33, user_id=8))
    assert listed.kind == "reply"
    board = listed.messages[0].text
    assert "Список справ" in board
    assert "Озвучка" in board and "Петро" in board
    assert "Публікація" in board and "Марія" in board
    assert "в роботі" in board or "відкрита" in board

    rendered = await turns.handle(
        turn(text="Юко, покажи список і прогрес", telegram_message_id=34)
    )
    assert rendered.kind == "reply"
    pretty = rendered.messages[0].text
    assert pretty.count("Озвучка") == 1
    assert "Публікація" in pretty
    assert "Петро" in pretty and "Марія" in pretty
    assert reply.calls == 0


async def _todo_reply(sessions, work, *, text: str, args: str | None, user_id: int = 8) -> str:
    sent: list[str] = []

    async def answer(reply_text, **kwargs):
        sent.append(reply_text)
        return Message(
            message_id=99,
            date=datetime(2026, 12, 23, 12, 0, 0),
            chat=Chat(id=-100, type="supergroup", title="Кафе"),
            from_user=User(id=99, is_bot=True, first_name="Юко"),
            text=reply_text,
        )

    message = Message(
        message_id=40,
        date=datetime(2026, 12, 23, 12, 0, 0),
        chat=Chat(id=-100, type="supergroup", title="Кафе"),
        from_user=User(id=user_id, is_bot=False, first_name="Іра", language_code="uk"),
        text=text,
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
        CommandObject(prefix="/", command="todo", args=args),
        commands,
        BotIdentity(id=99, username="yuko_bot"),
        work,
    )
    assert sent
    return sent[0]


@pytest.mark.asyncio
async def test_todo_shows_items_the_group_conversation_created(sessions) -> None:
    await _seed_plan_people(sessions)
    work = _service(sessions)
    turns, reply, _intent, _vibe = await build_turns(sessions, work=work)
    planned = await turns.handle(turn(text=PLAN))
    assert planned.kind == "reply"
    listed = await _todo_reply(sessions, work, text="/todo", args=None)
    assert "Відкритих справ немає" not in listed
    assert "Переклад" in listed and "Оля" in listed
    assert listed.count("Озвучка") == 2
    assert "Іра" in listed and "Петро" in listed
    assert "Публікація" in listed and "Марія" in listed

    aimed = await _todo_reply(sessions, work, text="/todo@yuko_bot", args=None)
    assert "Переклад" in aimed and "Публікація" in aimed
    assert "Відкритих справ немає" not in aimed

    await turns.handle(turn(text="Юко, Оля закінчила переклад", telegram_message_id=41))
    after = await _todo_reply(sessions, work, text="/todo", args=None)
    assert "Переклад" not in after
    assert after.count("Озвучка") == 2
    assert "Публікація" in after and "Марія" in after
    assert "Відкритих справ немає" not in after

    why = await turns.handle(turn(text="Юко, чому список порожній", telegram_message_id=42))
    assert why.kind == "reply"
    assert "Озвучка" in why.messages[0].text
    assert "Публікація" in why.messages[0].text
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_group_list_shows_assignee_names_not_you(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    await work.handle_command("add Підготувати столи", _ctx())
    listed = await work.handle_command("", _ctx(user_id=7))
    assert "Оля" in listed.text
    assert " · ти" not in listed.text


@pytest.mark.asyncio
async def test_plan_assignee_prefers_local_first_name_over_foreign_username(sessions) -> None:
    await _seed_plan_people(sessions)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=77, first_name="Інша", username="Оля")
    work = _service(sessions)
    planned = await work.handle_phrase(PLAN, _ctx())
    assert planned is not None
    items = await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0)
    translation = next(item for item in items if item.title == "Переклад")
    assert translation.assignee_user_id == 7


@pytest.mark.asyncio
async def test_plan_starter_and_finished_by_do_not_create_extra_items(sessions) -> None:
    await _seed_plan_people(sessions)
    work = _service(sessions)
    planned = await work.handle_phrase(
        "Юко, спочатку переклад зробила Оля. Потім озвучка — Іра.",
        _ctx(),
    )
    assert planned is not None
    items = await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0)
    assert [item.title for item in items] == ["Переклад", "Озвучка"]
    assert items[0].assignee_user_id == 7
    assert items[1].assignee_user_id == 8
    assert items[1].depends_on_id == items[0].id

    english = await work.handle_phrase(
        "Yuko, translation finished by Olha. Then dubbing by Ira.",
        _ctx(language="en"),
    )
    assert english is not None
    stored = await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0)
    dubbing = [item for item in stored if item.title == "Dubbing"]
    assert len(dubbing) == 1
    assert dubbing[0].assignee_user_id == 8


@pytest.mark.asyncio
async def test_explicit_username_beats_another_members_first_name(sessions) -> None:
    await _seed_plan_people(sessions)
    users = PostgresUserRepository(sessions)
    chats = PostgresChatRepository(sessions)
    await users.upsert(user_id=11, first_name="olha", username="otherolha")
    await chats.touch_member(-100, 11)
    work = _service(sessions)
    planned = await work.handle_phrase(
        "Юко, переклад зробив @olha. Потім озвучка — Іра.",
        _ctx(),
    )
    assert planned is not None
    items = await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0)
    translation = next(item for item in items if item.title == "Переклад")
    assert translation.assignee_user_id == 7


@pytest.mark.asyncio
async def test_ambiguous_first_name_does_not_fall_back_to_username(sessions) -> None:
    await _seed_plan_people(sessions)
    users = PostgresUserRepository(sessions)
    chats = PostgresChatRepository(sessions)
    await users.upsert(user_id=11, first_name="Оля", username="olha2")
    await users.upsert(user_id=12, first_name="Леся", username="Оля")
    await chats.touch_member(-100, 11)
    await chats.touch_member(-100, 12)
    work = _service(sessions)
    planned = await work.handle_phrase(
        "Юко, переклад зробила Оля. Потім озвучка — Іра.",
        _ctx(),
    )
    assert planned is not None
    items = await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0)
    translation = next(item for item in items if item.title == "Переклад")
    assert translation.assignee_user_id is None


@pytest.mark.asyncio
async def test_unresolved_plan_name_does_not_take_the_reply_target(sessions) -> None:
    await _seed_plan_people(sessions)
    work = _service(sessions)
    planned = await work.handle_phrase(
        "Юко, переклад наполовину зробила Невідома. Потім озвучка — Іра.",
        _ctx(reply_to_user_id=8),
    )
    assert planned is not None
    items = await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0)
    translation = next(item for item in items if item.title == "Переклад")
    dubbing = next(item for item in items if item.title == "Озвучка")
    assert translation.assignee_user_id is None
    assert dubbing.assignee_user_id == 8
