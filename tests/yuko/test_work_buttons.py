"""Take and Done buttons on the shared /todo list."""

from __future__ import annotations

import pytest

from tests.yuko.helpers import build_turns, turn
from yuko.i18n import en, uk
from yuko.repositories.chats import PostgresChatRepository
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.repositories.work_items import PostgresWorkItemRepository
from yuko.services.callbacks import CallbackService, parse_callback
from yuko.services.memory import MemoryService
from yuko.services.privacy import PrivacyService
from yuko.services.work import WorkContext, WorkService


def _service(sessions) -> WorkService:
    return WorkService(
        PostgresWorkItemRepository(sessions),
        PostgresUserRepository(sessions),
        PostgresChatRepository(sessions),
        pending=PostgresPendingActionRepository(sessions),
    )


def _callbacks(sessions, work: WorkService) -> CallbackService:
    users = PostgresUserRepository(sessions)
    pending = PostgresPendingActionRepository(sessions)
    return CallbackService(
        pending,
        MemoryService(PostgresFactRepository(sessions), pending),
        PrivacyService(users),
        users,
        work=work,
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


def _button(screen, prefix: str):
    for row in screen.rows:
        for button in row:
            if button.text.startswith(prefix):
                return button
    raise AssertionError(f"no button starting with {prefix!r}")


async def _press(callbacks: CallbackService, data: str, *, actor_id: int, chat_id: int = -100, thread_id: int = 0):
    parsed = parse_callback(data)
    assert parsed is not None
    token, verb = parsed
    assert token
    assert verb in {"take", "done"}
    return await callbacks.handle(
        data,
        actor_id,
        chat_id=chat_id,
        thread_id=thread_id,
    )


def test_help_and_usage_mention_take_and_done_buttons() -> None:
    assert "Взяти" in uk.TODO_USAGE and "Готово" in uk.TODO_USAGE
    assert "Взяти" in uk.HELP_PRIVATE and "Готово" in uk.HELP_PRIVATE
    assert "Взяти" in uk.HELP_GROUP and "Готово" in uk.HELP_GROUP
    assert "Take" in en.TODO_USAGE and "Done" in en.TODO_USAGE
    assert "Take" in en.HELP_PRIVATE and "Done" in en.HELP_PRIVATE
    assert "Take" in en.HELP_GROUP and "Done" in en.HELP_GROUP
    assert uk.TODO_TAKE_N.format(n=3) == "Взяти · 3"
    assert uk.TODO_DONE_N.format(n=3) == "Готово · 3"
    assert en.TODO_TAKE_N.format(n=3) == "Take · 3"
    assert en.TODO_DONE_N.format(n=3) == "Done · 3"


@pytest.mark.asyncio
async def test_open_list_shows_take_and_done_buttons(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    await work.handle_command("add Підготувати столи", _ctx())
    item_id = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0))[0].id
    listed = await work.handle_command("", _ctx(user_id=8))
    take = _button(listed, "Взяти")
    done = _button(listed, "Готово")
    assert take.text == f"Взяти · {item_id}"
    assert done.text == f"Готово · {item_id}"
    assert take.callback_data and take.callback_data.startswith("cb:")
    assert done.callback_data and done.callback_data.startswith("cb:")
    assert "Підготувати" not in (take.callback_data or "")
    closed = await work.handle_command("done", _ctx())
    assert closed.rows == ()


@pytest.mark.asyncio
async def test_anyone_in_the_chat_can_take_an_item(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    callbacks = _callbacks(sessions, work)
    await work.handle_command("add Меню", _ctx())
    listed = await work.handle_command("", _ctx())
    take = _button(listed, "Взяти")
    outcome = await _press(callbacks, take.callback_data or "", actor_id=9)
    assert outcome.changed
    assert outcome.edit is not None
    assert "Петро" in outcome.edit.text
    assert "тепер на ти" not in outcome.edit.text
    stored = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0))[0]
    assert stored.assignee_user_id == 9
    assert stored.status == "doing"
    denied = await work.handle_command(f"{stored.id} progress нотатка", _ctx(user_id=8))
    assert "лише автор і виконавець" in denied.text
    allowed = await work.handle_command(f"{stored.id} progress меню набрано", _ctx(user_id=9))
    assert "меню набрано" in allowed.text


@pytest.mark.asyncio
async def test_done_stays_with_creator_and_assignee(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    callbacks = _callbacks(sessions, work)
    await work.handle_command("add Молоко", _ctx())
    listed = await work.handle_command("", _ctx())
    done = _button(listed, "Готово")
    refused = await _press(callbacks, done.callback_data or "", actor_id=9)
    assert refused.alert
    assert "лише автор і виконавець" in refused.toast
    stored = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0))[0]
    assert stored.status == "open"
    closed = await _press(callbacks, done.callback_data or "", actor_id=7)
    assert closed.changed
    stored = await PostgresWorkItemRepository(sessions).get(stored.id)
    assert stored is not None
    assert stored.status == "done"


@pytest.mark.asyncio
async def test_done_warns_when_another_item_still_waits(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    callbacks = _callbacks(sessions, work)
    repo = PostgresWorkItemRepository(sessions)
    await work.handle_command("add Молоко", _ctx())
    await work.handle_command("add Меню", _ctx())
    first, second = await repo.list_in_thread(-100, 0)
    await work.handle_command(f"{second.id} depends {first.id}", _ctx())
    listed = await work.handle_command("", _ctx())
    done = None
    for row in listed.rows:
        if row[1].text == f"Готово · {first.id}":
            done = row[1]
    assert done is not None
    outcome = await _press(callbacks, done.callback_data or "", actor_id=7)
    assert outcome.edit is not None
    assert f"#{second.id}" in outcome.edit.text
    assert "ще чекають" in outcome.edit.text
    kept = await repo.get(second.id)
    assert kept is not None
    assert kept.status == "open"


@pytest.mark.asyncio
async def test_repeated_and_stale_taps_are_refused(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    callbacks = _callbacks(sessions, work)
    await work.handle_command("add Серветки", _ctx())
    listed = await work.handle_command("", _ctx())
    take = _button(listed, "Взяти")
    first = await _press(callbacks, take.callback_data or "", actor_id=8)
    assert first.changed
    repeat = await _press(callbacks, take.callback_data or "", actor_id=8)
    assert repeat.alert
    assert "недійсна" in repeat.toast
    listed = await work.handle_command("", _ctx())
    done = _button(listed, "Готово")
    item_id = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0))[0].id
    await work.handle_command(f"{item_id} done", _ctx(user_id=8))
    stale = await _press(callbacks, done.callback_data or "", actor_id=8)
    assert stale.alert
    assert "закрита" in stale.toast or "недійсна" in stale.toast


@pytest.mark.asyncio
async def test_buttons_stay_in_their_chat_and_thread(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    callbacks = _callbacks(sessions, work)
    await work.handle_command("add Тема", _ctx(thread_id=4))
    listed = await work.handle_command("", _ctx(thread_id=4))
    take = _button(listed, "Взяти")
    other_chat = await _press(
        callbacks, take.callback_data or "", actor_id=8, chat_id=-200
    )
    assert other_chat.alert
    other_thread = await _press(
        callbacks, take.callback_data or "", actor_id=8, thread_id=9
    )
    assert other_thread.alert
    stored = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 4))[0]
    assert stored.assignee_user_id == 7
    taken = await _press(
        callbacks, take.callback_data or "", actor_id=8, thread_id=4
    )
    assert taken.changed
    stored = await PostgresWorkItemRepository(sessions).get(stored.id)
    assert stored is not None
    assert stored.assignee_user_id == 8


@pytest.mark.asyncio
async def test_private_item_button_does_not_leak(sessions) -> None:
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
    work = _service(sessions)
    callbacks = _callbacks(sessions, work)
    listed = await work.handle_command("", _ctx(user_id=7))
    assert "таємна справа Олі" in listed.text
    take = _button(listed, "Взяти")
    hidden = await _press(callbacks, take.callback_data or "", actor_id=8)
    assert hidden.alert
    assert "таємна справа Олі" not in (hidden.toast or "")
    stored = await repo.get(secret.id)
    assert stored is not None
    assert stored.assignee_user_id == 7


@pytest.mark.asyncio
async def test_english_list_uses_take_and_done_labels(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    await work.handle_command("add Buy milk", _ctx(language="en"))
    listed = await work.handle_command("", _ctx(language="en", user_id=8))
    assert _button(listed, "Take").text.startswith("Take · ")
    assert _button(listed, "Done").text.startswith("Done · ")


@pytest.mark.asyncio
async def test_named_list_phrase_also_gets_buttons(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    turns, _reply, _intent, _vibe = await build_turns(sessions, work=work)
    await turns.handle(turn(text="Юко, додай справу: замовити молоко"))
    listed = await turns.handle(turn(text="Юко, список справ", telegram_message_id=12))
    assert listed.kind == "reply"
    assert listed.screen is not None
    assert listed.screen.rows
    assert listed.screen.rows[0][0].text.startswith("Взяти · ")


@pytest.mark.asyncio
async def test_take_accepts_a_member_who_has_not_spoken(sessions) -> None:
    await _seed(sessions)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=10, first_name="Марко", username="marko")
    work = _service(sessions)
    callbacks = _callbacks(sessions, work)
    await work.handle_command("add Меню", _ctx())
    listed = await work.handle_command("", _ctx())
    take = _button(listed, "Взяти")
    outcome = await _press(callbacks, take.callback_data or "", actor_id=10)
    assert outcome.changed
    stored = (await PostgresWorkItemRepository(sessions).list_in_thread(-100, 0))[0]
    assert stored.assignee_user_id == 10
    member = await PostgresChatRepository(sessions).get_member(-100, 10)
    assert member is not None


@pytest.mark.asyncio
async def test_open_list_caps_buttons_at_fifty_items(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    repo = PostgresWorkItemRepository(sessions)
    for index in range(51):
        await repo.create(
            chat_id=-100,
            thread_id=0,
            created_by=7,
            visibility="chat",
            title=f"Справа {index + 1}",
            assignee_user_id=7,
        )
    listed = await work.handle_command("", _ctx())
    assert listed.text.count("Справа ") == 51
    assert len(listed.rows) == 50
    assert sum(len(row) for row in listed.rows) == 100


@pytest.mark.asyncio
async def test_take_does_not_reopen_an_item_closed_first(sessions) -> None:
    await _seed(sessions)
    work = _service(sessions)
    callbacks = _callbacks(sessions, work)
    repo = PostgresWorkItemRepository(sessions)
    await work.handle_command("add Молоко", _ctx())
    listed = await work.handle_command("", _ctx())
    take = _button(listed, "Взяти")
    done = _button(listed, "Готово")
    closed = await _press(callbacks, done.callback_data or "", actor_id=7)
    assert closed.changed
    stale_take = await _press(callbacks, take.callback_data or "", actor_id=9)
    assert stale_take.alert
    stored = (await repo.list_in_thread(-100, 0))[0]
    assert stored.status == "done"
    assert stored.assignee_user_id == 7
    missed = await repo.take_if_open(stored.id, 9)
    assert missed is None
